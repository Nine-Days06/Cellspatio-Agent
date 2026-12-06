"""POST /api/chat：SSE 流端点。工作线程跑 run_turn，事件经回合注册表回传。"""

from __future__ import annotations

import hashlib
import logging
import threading
from contextlib import ExitStack
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.api.chat_service import BeforeDone, persist_message, run_turn
from src.api.deps import StoreDep
from src.api.errors import store_status
from src.api.events import make_event
from src.api.research_context import (
    ResearchContextConflict,
    ResearchContextInvalid,
    resolve_text,
)
from src.api.session_locks import session_guard
from src.api.turn_registry import Turn, TurnGone, turn_registry
from src.ui.session_store import SessionStore
from src.ui.session_title import maybe_name_session
from src.ui.store_errors import StoreError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class ResearchContextSelection(BaseModel):
    """本轮要引用的项目背景；版本必须与预览一致。"""

    project_id: str
    version: int
    fields: list[str] = Field(default_factory=list, max_length=5)


class ChatRequest(BaseModel):
    """POST /api/chat 请求体。"""

    session_id: str
    prompt: str
    research_context: ResearchContextSelection | None = None
    discussion: bool = False
    submission_id: str | None = Field(default=None, max_length=128)


class StopRequest(BaseModel):
    """POST /api/chat/turns/{turn_id}/stop 请求体。"""

    session_id: str


@router.post("/chat")
async def chat(body: ChatRequest, request: Request, store: StoreDep) -> StreamingResponse:
    """单请求即一个完整 SSE 流：事件顺序为 delta/tool_status/confirm_card/chart → done。"""
    agent = request.app.state.agent
    session = store.get_session(body.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    selection = body.research_context
    try:
        research_text = resolve_text(
            store,
            session,
            selection.project_id if selection else None,
            selection.version if selection else None,
            selection.fields if selection else None,
        )
    except StoreError as exc:
        raise HTTPException(status_code=store_status(exc), detail=str(exc)) from exc
    except ResearchContextConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ResearchContextInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    request_key = hashlib.sha256(
        f"{body.prompt}\x00{research_text or ''}\x00{int(body.discussion)}".encode()
    ).hexdigest()
    if body.submission_id:
        existing = turn_registry.find(body.session_id, body.submission_id)
        if existing is not None:
            if existing.request_key != request_key:
                raise HTTPException(status_code=409, detail="同一提交身份的内容不一致")
            return _replay(existing)
        if turn_registry.is_evicted(body.session_id, body.submission_id):
            raise HTTPException(status_code=410, detail="回合缓冲已过期；请以已保存的会话消息为准")

    # 锁要跨 worker 生命周期，不能用 with 包住路由本体的返回。
    guard = ExitStack()
    guard.enter_context(session_guard(body.session_id))

    try:
        turn = turn_registry.create(body.session_id, body.submission_id, request_key)

        def emit(event: dict[str, Any]) -> bool:
            """工作线程侧发射。已中止时返回 False（协作式取消信号）。"""
            return turn_registry.append(turn, event) is not None

        partial: list[str] = []

        def emit_recording(event: dict[str, Any]) -> bool:
            """记录已生成的增量文本，异常中断时才能把部分回答落库。"""
            if (
                event.get("type") == "delta"
                and event.get("source") != "reasoning"
                and isinstance(event.get("text"), str)
            ):
                partial.append(event["text"])
            return emit(event)

        def worker() -> None:
            try:
                try:
                    run_turn(
                        agent,
                        store,
                        body.session_id,
                        body.prompt,
                        emit_recording,
                        before_done=_auto_name(agent),
                        research_context=research_text,
                        discussion=body.discussion,
                    )
                except Exception as exc:  # 任何失败都要变成 error 事件
                    logger.exception("chat run_turn failed")  # except 块内自动带 traceback
                    # 已生成的文本不能只留在前端草稿里：断线后用户刷新就永久丢失。
                    if partial:
                        try:
                            persist_message(store, body.session_id, "".join(partial))
                        except Exception:  # pragma: no cover - 落库失败不掩盖原始错误
                            logger.exception("failed to persist partial chat answer")
                    emit(
                        make_event("error", message=str(exc) or type(exc).__name__, retryable=True)
                    )
            finally:
                guard.close()
                turn_registry.finish(turn)

        threading.Thread(target=worker, name="chat-worker", daemon=True).start()
    except Exception:  # 起流前失败必须先还锁，否则会话永久 409
        guard.close()
        raise

    return StreamingResponse(
        turn_registry.follow(turn, 0),
        media_type="text/event-stream",
        headers={**SSE_HEADERS, "X-Turn-Id": turn.turn_id},
    )


@router.get("/chat/turns/{turn_id}")
async def resume_turn(turn_id: str, store: StoreDep, after: int = 0) -> StreamingResponse:
    """按游标补发回合事件；运行中持续跟随，已完成则回放后结束。"""
    return _resume(turn_id, after, store)


def _load_turn(turn_id: str, store: SessionStore) -> Turn:
    """按 id 取回合并校验会话归属；未知回合 410，非本工作区 404。"""
    try:
        turn = turn_registry.get(turn_id)
    except TurnGone as exc:
        raise HTTPException(
            status_code=410, detail="回合已不可恢复；请以已保存的会话消息为准"
        ) from exc
    if store.get_session(turn.session_id) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return turn


def _resume(turn_id: str, after: int, store: StoreDep) -> StreamingResponse:
    """校验回合归属后返回补发流；未知回合 410，非本工作区 404。"""
    turn = _load_turn(turn_id, store)
    _check_replayable(turn, after)
    return _stream(turn, after)


def _replay(turn: Turn) -> StreamingResponse:
    """重复提交：回放同一回合，不新起模型调用。"""
    _check_replayable(turn, 0)
    return _stream(turn, 0)


def _check_replayable(turn: Turn, after: int) -> None:
    """游标超出缓冲时映射 410。"""
    try:
        turn_registry.check_replayable(turn, after)
    except TurnGone as exc:
        raise HTTPException(
            status_code=410, detail="回合缓冲已过期；请以已保存的会话消息为准"
        ) from exc


def _stream(turn: Turn, after: int) -> StreamingResponse:
    """统一 SSE 响应头。"""
    return StreamingResponse(
        turn_registry.follow(turn, after),
        media_type="text/event-stream",
        headers={**SSE_HEADERS, "X-Turn-Id": turn.turn_id},
    )


@router.post("/chat/turns/{turn_id}/stop")
def stop_turn(turn_id: str, body: StopRequest, store: StoreDep) -> dict[str, Any]:
    """显式停止指定回合；终态仍由 worker 正常落库。"""
    turn = _load_turn(turn_id, store)
    if body.session_id != turn.session_id:
        raise HTTPException(status_code=404, detail="会话不存在")
    turn_registry.stop(turn)
    return {"turn_id": turn.turn_id, "stopped": True}


def _auto_name(agent: Any) -> BeforeDone:
    """首轮问答完成后的自动命名挂点；无 LLM 客户端时由命名模块自行跳过。"""

    def hook(store: SessionStore, session_id: str) -> None:
        maybe_name_session(
            store,
            session_id,
            getattr(agent, "llm_client", None),
            getattr(agent, "llm_model", "") or "",
        )

    return hook
