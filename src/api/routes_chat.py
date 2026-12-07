"""POST /api/chat：SSE 流端点。工作线程跑 run_turn，事件经回合注册表回传。"""

from __future__ import annotations

import copy
import hashlib
import json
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
from src.api.selected_cluster import ClusterContextError, cluster_receiver, prepare
from src.api.session_locks import session_guard
from src.api.stage_lookup import run_qc_root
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


class ClusterRecipient(BaseModel):
    """预览展示的接收方；与当前设置不一致时要求重新预览。"""

    provider: str = ""
    model: str = ""
    endpoint: str = ""
    endpoint_label: str = ""


class ClusterContextSelection(BaseModel):
    """服务端预览返回的单簇身份；客户端只能原样回传。"""

    project_id: str
    session_id: str
    run_id: str
    cluster_attempt_id: str
    marker_attempt_id: str
    cluster_id: str = Field(max_length=32)
    review_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    recipient: ClusterRecipient


class ChatRequest(BaseModel):
    """POST /api/chat 请求体。"""

    session_id: str
    prompt: str
    research_context: ResearchContextSelection | None = None
    cluster_context: ClusterContextSelection | None = None
    discussion: bool = False
    submission_id: str | None = Field(default=None, max_length=128)


class StopRequest(BaseModel):
    """POST /api/chat/turns/{turn_id}/stop 请求体。"""

    session_id: str


def _resolve_cluster(
    store: SessionStore,
    session: dict[str, Any],
    selection: ClusterContextSelection | None,
    request: Request,
) -> dict[str, Any] | None:
    """按服务端预览身份重算单簇资料；任何变化都要求重新预览。"""
    if selection is None:
        return None
    if selection.session_id != session["id"] or session.get("project_id") != selection.project_id:
        raise ClusterContextError("会话或项目已变化，请重新预览单簇资料")
    if session.get("archived_at"):
        raise ClusterContextError("会话已归档，请重新预览单簇资料")
    run = store.get_qc_run(session["id"], selection.run_id)
    if run is None:
        raise ClusterContextError("运行已不可用，请重新预览单簇资料")
    cluster = run.attempt("cluster", selection.cluster_attempt_id)
    if cluster is None:
        raise ClusterContextError("聚类尝试已变化，请重新预览单簇资料")
    marker = run.attempt("marker", selection.marker_attempt_id, selection.cluster_attempt_id)
    if marker is None:
        raise ClusterContextError("marker 尝试已变化，请重新预览单簇资料")
    try:
        root = run_qc_root(request.app.state.analysis_roots, run)
    except (ValueError, OSError):
        raise ClusterContextError("QC 目录不可读取，请重新预览单簇资料") from None
    settings_store = getattr(request.app.state, "llm_settings_store", None)
    saved = settings_store.get() if settings_store else None
    agent = getattr(request.app.state, "agent", None)
    runtime = getattr(agent, "agent_runtime", None)
    client = getattr(runtime, "llm_client", None)
    model = getattr(runtime, "model", "") or getattr(agent, "llm_model", "") or ""
    prepared = prepare(
        project_id=selection.project_id,
        session_id=session["id"],
        run=run,
        cluster=cluster,
        marker=marker,
        cluster_id=selection.cluster_id,
        root=root,
        recipient=cluster_receiver(saved, client, model),
    )
    if prepared["version"] != selection.version:
        raise ClusterContextError("单簇资料已变化，请重新预览")
    if prepared["identity"]["review_id"] != selection.review_id:
        raise ClusterContextError("marker 复核已变化，请重新预览")
    if prepared["recipient"] != selection.recipient.model_dump():
        raise ClusterContextError("接收方已变化，请重新预览")
    if runtime is not None:
        # 只在带引用时冻结本轮实际使用的客户端与型号，避免验证后被热切。
        frozen = copy.copy(runtime)
        frozen.llm_client = client
        frozen.model = model
        prepared["runtime"] = frozen
    local, unavailable = _cluster_knowledge(request)
    prepared["knowledge_backend"] = local
    prepared["retrieval_unavailable"] = unavailable
    return prepared


LOCAL_RETRIEVAL_UNAVAILABLE = "本轮引用所选簇时只可使用本机资料库；当前检索不可用。"


def _cluster_knowledge(request: Request) -> tuple[Any | None, str | None]:
    """提交时锁定本机资料库；远程、服务端或关闭都视为本轮检索不可用。"""
    backend = getattr(request.app.state, "knowledge_backend", None)
    settings = getattr(backend, "settings", None)
    name = str(getattr(settings, "backend", "") or "")
    local = getattr(backend, "backends", {}).get("local") if backend is not None else None
    if name == "local" and local is not None:
        return local, None
    return None, LOCAL_RETRIEVAL_UNAVAILABLE


def _request_key(body: ChatRequest) -> str:
    """幂等键覆盖除 submission_id 外的完整请求字段，不读源文件或复核。"""
    payload = body.model_dump(exclude={"submission_id"})
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


@router.post("/chat")
async def chat(body: ChatRequest, request: Request, store: StoreDep) -> StreamingResponse:
    """单请求即一个完整 SSE 流：事件顺序为 delta/tool_status/confirm_card/chart → done。"""
    agent = request.app.state.agent
    session = store.get_session(body.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    request_key = _request_key(body)

    # 已注册的提交身份直接回放，不重读研究背景或簇来源；新提交才校验。
    if body.submission_id:
        existing = turn_registry.find(body.session_id, body.submission_id)
        if existing is not None:
            if existing.request_key != request_key:
                raise HTTPException(status_code=409, detail="同一提交身份的内容不一致")
            return _replay(existing)
        if turn_registry.is_evicted(body.session_id, body.submission_id):
            raise HTTPException(status_code=410, detail="回合缓冲已过期；请以已保存的会话消息为准")

    if body.cluster_context is not None and not body.discussion:
        raise HTTPException(status_code=422, detail="引用单簇资料需要进入只读方法讨论")

    # 锁要跨 worker 生命周期，覆盖整个生成期间；否则归档、删除、确认与本地输入
    # 都能在普通回合生成中插入。锁只到 worker 收尾，不跟客户端连接退出。
    guard = ExitStack()
    guard.enter_context(session_guard(body.session_id))
    turn: Turn | None = None
    try:
        # 拿锁后重读会话：等待期间归属、归档或标题可能已变化。
        session = store.get_session(body.session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        if body.submission_id:
            existing = turn_registry.find(body.session_id, body.submission_id)
            if existing is not None:
                if existing.request_key != request_key:
                    raise HTTPException(status_code=409, detail="同一提交身份的内容不一致")
                guard.close()
                return _replay(existing)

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

        try:
            cluster = _resolve_cluster(store, session, body.cluster_context, request)
        except ClusterContextError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        turn = turn_registry.create(body.session_id, body.submission_id, request_key)

        def emit(event: dict[str, Any]) -> bool:
            """工作线程侧发射。已中止时返回 False（协作式取消信号）。"""
            delivered = turn_registry.append(turn, event) is not None
            if event.get("type") in ("done", "error"):
                # 落库已完成才发终态；此时释放会话锁，客户端看到 done 后即可操作。
                guard.close()
            return delivered

        partial: list[str] = []
        cluster_binding = (
            {**cluster["identity"], "version": cluster["version"]} if cluster else None
        )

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
                        before_done=None if cluster else _auto_name(agent),
                        research_context=research_text,
                        cluster_context=cluster["summary"] if cluster else None,
                        cluster_binding=cluster_binding,
                        runtime=cluster.get("runtime") if cluster else None,
                        knowledge_backend=cluster.get("knowledge_backend") if cluster else None,
                        knowledge_unavailable=(
                            cluster.get("retrieval_unavailable") if cluster else None
                        ),
                        discussion=body.discussion,
                    )
                except Exception as exc:  # 任何失败都要变成 error 事件
                    logger.exception("chat run_turn failed")  # except 块内自动带 traceback
                    # 已生成的文本不能只留在前端草稿里：断线后用户刷新就永久丢失。
                    if partial:
                        try:
                            # 异常前已发出的正文可能复述摘要，落库时同样只留本地绑定，
                            # 让下一轮 prepare_history 能把它换成无内容占位。
                            persist_message(
                                store,
                                body.session_id,
                                "".join(partial),
                                results=(
                                    {"selected_cluster": cluster_binding}
                                    if cluster_binding is not None
                                    else None
                                ),
                            )
                        except Exception:  # pragma: no cover - 落库失败不掩盖原始错误
                            logger.exception("failed to persist partial chat answer")
                    emit(
                        make_event("error", message=str(exc) or type(exc).__name__, retryable=True)
                    )
            finally:
                guard.close()
                turn_registry.finish(turn)

        threading.Thread(target=worker, name="chat-worker", daemon=True).start()
    except Exception:  # 校验或起线程失败都要先还锁并收尾注册
        guard.close()
        if turn is not None:
            turn_registry.finish(turn)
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
