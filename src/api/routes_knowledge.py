"""本地私有知识库管理接口，以及服务端只读检索接口。"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from src.knowledge.backend import (
    RemoteKnowledgeSearchBackend,
    SearchRequest,
    envelope_from_retrieval,
)
from src.knowledge.local_library import LibraryError
from src.knowledge.settings import KnowledgeSettings
from src.knowledge.tokens import KnowledgeTokenStore, TokenRateLimiter, default_token_db

local_router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
server_router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

_DOC_ID = re.compile(r"^[0-9a-f]{64}$")


class SettingsBody(BaseModel):
    """知识后端设置；token 只进内存，不落盘。"""

    backend: str
    remote_url: str = ""
    token: str | None = None


class SaveAnswerBody(BaseModel):
    """把一条回答显式保存为本地知识文档。"""

    question: str
    answer: str
    citations: list[dict[str, Any]] = Field(default_factory=list)
    project_id: str | None = None


class TestRemoteBody(BaseModel):
    """测试服务器地址与令牌。"""

    remote_url: str
    token: str


class ServerSearchBody(BaseModel):
    """服务端只读检索参数。"""

    query: str
    scope: str = "answer"
    max_evidence: int | None = None
    cursor: str | None = None
    sources_only: bool = False
    source_id: str | None = None


def _library(request: Request) -> Any:
    """取本地库；未启用时 404。"""
    library = getattr(request.app.state, "knowledge_library", None)
    if library is None:
        raise HTTPException(status_code=404, detail="本地知识库未启用")
    return library


def _settings(request: Request) -> Any:
    """取设置存储；未启用时 404。"""
    store = getattr(request.app.state, "knowledge_settings_store", None)
    if store is None:
        raise HTTPException(status_code=404, detail="知识设置未启用")
    return store


@local_router.get("/library")
def library_view(request: Request) -> dict[str, Any]:
    """列出本地文档与占用；不返回存储路径。"""
    library = _library(request)
    return {"documents": library.list_documents(), "stats": library.stats()}


@local_router.post("/library/import")
async def import_document(
    request: Request,
    file: Annotated[UploadFile, File()],
    project_id: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    """接收本机浏览器选择的文件；写入本地库，不转发服务器。"""
    library = _library(request)
    data = await file.read()
    if len(data) > 100 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="单个文件不能超过 100 MB")
    try:
        document = library.import_bytes(
            data,
            file.filename or "document",
            project_id=project_id,
            mime_type=file.content_type or "",
        )
    except LibraryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"document": document}


@local_router.post("/library/{doc_id}/retry")
def retry_document(request: Request, doc_id: str) -> dict[str, Any]:
    """重新解析失败文档。"""
    _validate_doc_id(doc_id)
    try:
        document = _library(request).retry(doc_id)
    except LibraryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"document": document}


@local_router.delete("/library/{doc_id}")
def delete_document(request: Request, doc_id: str) -> dict[str, Any]:
    """删除文档、片段、索引与存储文件。"""
    _validate_doc_id(doc_id)
    try:
        _library(request).delete(doc_id)
    except LibraryError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"deleted": doc_id}


@local_router.post("/library/clear")
def clear_library(request: Request) -> dict[str, Any]:
    """清空本地知识库；前端必须二次确认。"""
    _library(request).clear()
    return {"ok": True}


@local_router.post("/library/save-answer")
def save_answer(request: Request, body: SaveAnswerBody) -> dict[str, Any]:
    """显式保存回答；聊天记录本身不会自动全量入库。"""
    document = _library(request).save_answer(
        question=body.question,
        answer=body.answer,
        citations=body.citations,
        project_id=body.project_id,
    )
    return {"document": document}


@local_router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    """读取后端、服务器地址以及是否已有内存令牌。"""
    return _settings(request).get().view()


@local_router.put("/settings")
def update_settings(request: Request, body: SettingsBody) -> dict[str, Any]:
    """保存设置；令牌不写入项目文件。"""
    try:
        settings = _settings(request).update(
            backend=body.backend, remote_url=body.remote_url, token=body.token
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return settings.view()


@local_router.post("/settings/test")
def test_remote(body: TestRemoteBody) -> dict[str, Any]:
    """只发送一条连通性查询，分别报告成功、未授权、限流与网络失败。"""
    settings = KnowledgeSettings(backend="remote", remote_url=body.remote_url)
    settings.set_remote_token(body.token)
    backend = RemoteKnowledgeSearchBackend(_SettingsView(settings), timeout=15)
    result = backend.search(
        SearchRequest(query="connectivity test", scope="answer", max_evidence=1)
    )
    if result.error is None:
        return {"ok": True, "message": "连接成功"}
    return {
        "ok": False,
        "reason": result.error.reason,
        "message": result.error.message,
    }


@server_router.post("/search")
def server_search(
    request: Request,
    body: ServerSearchBody,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """只读检索：只返回证据与来源，不生成答案，不接受任何上传。"""
    token = _bearer(authorization)
    store = _token_store(request)
    record = store.verify(token)
    if record is None:
        raise HTTPException(status_code=401, detail="知识令牌无效或已撤销")
    limiter = _limiter(request)
    if not limiter.allow(str(record["id"]), int(record["per_minute"])):
        raise HTTPException(status_code=429, detail="知识检索请求过于频繁")
    if body.scope not in ("answer", "survey", "exhaustive"):
        raise HTTPException(status_code=400, detail=f"不支持的检索范围：{body.scope}")
    backend = getattr(request.app.state, "server_knowledge_backend", None)
    if backend is None:
        raise HTTPException(status_code=503, detail="知识检索服务暂时不可用")
    payload = SearchRequest(
        query=body.query,
        scope=body.scope,
        max_evidence=body.max_evidence,
        cursor=body.cursor,
        sources_only=body.sources_only,
        source_id=body.source_id,
        deadline=time.monotonic() + 60,
    )
    result = envelope_from_retrieval(payload, backend.search(payload))
    if result.get("outcome") == "invalid_cursor":
        raise HTTPException(status_code=400, detail=result["message"])
    if result.get("outcome") == "knowledge_unavailable":
        raise HTTPException(status_code=503, detail=result["message"])
    return result


def _validate_doc_id(doc_id: str) -> None:
    """只接受 64 位十六进制文档 id。"""
    if not _DOC_ID.match(doc_id):
        raise HTTPException(status_code=400, detail="文档标识无效")


def _bearer(header: str | None) -> str:
    """从 Authorization 取 Bearer 明文。"""
    if not header or not header.lower().startswith("bearer "):
        return ""
    return header[7:].strip()


def _token_store(request: Request) -> KnowledgeTokenStore:
    """按应用状态或环境变量懒加载令牌库。"""
    store = getattr(request.app.state, "knowledge_token_store", None)
    if store is None:
        path = os.environ.get("CELLSPATIO_KNOWLEDGE_TOKENS_DB", "").strip()
        store = KnowledgeTokenStore(Path(path) if path else default_token_db())
        request.app.state.knowledge_token_store = store
    return store


def _limiter(request: Request) -> TokenRateLimiter:
    """按应用状态懒加载进程内限速器。"""
    limiter = getattr(request.app.state, "knowledge_token_limiter", None)
    if limiter is None:
        limiter = TokenRateLimiter()
        request.app.state.knowledge_token_limiter = limiter
    return limiter


class _SettingsView:
    """让测试连接复用 RemoteKnowledgeSearchBackend 的最小设置视图。"""

    def __init__(self, settings: KnowledgeSettings) -> None:
        """保存一次性设置视图。"""
        self._settings = settings

    def get(self) -> KnowledgeSettings:
        """返回设置对象。"""
        return self._settings
