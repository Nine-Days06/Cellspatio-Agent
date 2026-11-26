"""知识检索后端接缝：对话工具只依赖统一接口，不关心证据来自本地还是服务器。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from src.knowledge import qa

RETRIEVAL_DISABLED = "disabled"
RETRIEVAL_UNAUTHORIZED = "unauthorized"
RETRIEVAL_RATE_LIMITED = "rate_limited"
KNOWLEDGE_KB_VERSION = "1"
RETRIEVAL_NETWORK = "network_error"


@dataclass(frozen=True)
class SearchRequest:
    """一次只读检索的参数；deadline 以 time.monotonic() 为基准。"""

    query: str
    scope: str = "answer"
    max_evidence: int | None = None
    cursor: str | None = None
    sources_only: bool = False
    source_id: str | None = None
    project_id: str | None = None
    include_run_memory: bool = False
    run_memory_only: bool = False
    deadline: float = 0.0


class KnowledgeSearchBackend(Protocol):
    """检索后端协议：返回证据包，不生成答案。"""

    name: str

    def search(
        self, request: SearchRequest, *, reranker: qa.Reranker | None = None
    ) -> qa.EvidenceRetrieval:
        """执行只读检索。"""


def _limits(scope: str, max_evidence: int | None) -> dict[str, Any]:
    """按 scope 计算检索参数，服务端与本地后端共用同一套含义。"""
    if scope == "answer":
        return {
            "max_evidence": qa.evidence_limit(
                max_evidence, default=qa.ANSWER_DEFAULT_EVIDENCE, hard=qa.ANSWER_MAX_EVIDENCE
            ),
            "content_chars": 0,
        }
    if scope == "survey":
        source_limit = qa.evidence_limit(
            max_evidence, default=qa.SURVEY_DEFAULT_SOURCES, hard=qa.SURVEY_MAX_SOURCES
        )
        return {
            "max_evidence": source_limit * qa.SURVEY_MAX_EVIDENCE_PER_SOURCE,
            "content_chars": qa.SURVEY_EVIDENCE_CHARS,
            "max_sources": source_limit,
            "per_source_max": qa.SURVEY_MAX_EVIDENCE_PER_SOURCE,
        }
    return {
        "page_sources": qa.evidence_limit(
            max_evidence,
            default=qa.EXHAUSTIVE_PAGE_SOURCES,
            hard=qa.EXHAUSTIVE_PAGE_SOURCES,
        )
    }


class ServerKnowledgeSearchBackend:
    """现有 LightRAG 检索：保留重试、重排与分页行为。"""

    name = "server"

    def __init__(self, knowledge_client: Any, *, timeout: float | None = None) -> None:
        """保存 LightRAG 客户端；超时为空时读取环境配置。"""
        self.knowledge_client = knowledge_client
        self.timeout = timeout

    def _timeout(self) -> float:
        """返回本次检索的超时秒数。"""
        if self.timeout is not None:
            return self.timeout
        from src.config import env_int

        return float(env_int("AGENT_KNOWLEDGE_TIMEOUT", 60))

    def search(
        self, request: SearchRequest, *, reranker: qa.Reranker | None = None
    ) -> qa.EvidenceRetrieval:
        """服务端检索一次；服务故障按既有规则重试一次。"""
        kwargs = _limits(request.scope, request.max_evidence)
        timeout = self._timeout()
        kwargs.update(
            {
                "scope": request.scope,
                "cursor": request.cursor,
                "sources_only": request.sources_only,
                "source_id": request.source_id,
                "reranker": reranker,
            }
        )
        deadline = request.deadline or (time.monotonic() + timeout)
        result = qa.retrieve_evidence(
            self.knowledge_client, request.query, deadline=deadline, **kwargs
        )
        retryable = {
            qa.RETRIEVAL_CALL_FAILED,
            qa.RETRIEVAL_DEADLINE,
            qa.RETRIEVAL_SERVICE_FAILURE,
        }
        if result.error is not None and result.error.reason in retryable:
            result = qa.retrieve_evidence(
                self.knowledge_client,
                request.query,
                deadline=time.monotonic() + timeout,
                **kwargs,
            )
        result.config.setdefault("corpus", "server")
        return result


class OffKnowledgeSearchBackend:
    """用户显式关闭知识检索；这不是空证据，也不是服务故障。"""

    name = "off"

    def search(
        self, request: SearchRequest, *, reranker: qa.Reranker | None = None
    ) -> qa.EvidenceRetrieval:
        """返回明确的关闭状态。"""
        return qa.EvidenceRetrieval.failed(
            "知识检索已关闭。",
            reason=RETRIEVAL_DISABLED,
            config={"retrieval_calls": 0, "corpus": "off"},
        )


class LocalKnowledgeSearchBackend:
    """本地私有库检索；不回退服务器，也不把正文送出本机。"""

    name = "local"

    def __init__(self, library: Any) -> None:
        """包装本地 SQLite 库。"""
        self.library = library

    def search(
        self, request: SearchRequest, *, reranker: qa.Reranker | None = None
    ) -> qa.EvidenceRetrieval:
        """调用本地 SQLite 库；损坏游标转为明确的 invalid_cursor。"""
        try:
            return self.library.search(request, reranker=None)
        except ValueError:
            return qa.EvidenceRetrieval.failed(
                "检索游标无效，请重新开始检索。",
                reason=qa.RETRIEVAL_INVALID_CURSOR,
                config={"retrieval_calls": 0, "corpus": "local"},
            )
        except Exception:  # noqa: BLE001 - 本地库故障不暴露路径或 SQL
            return qa.EvidenceRetrieval.failed(
                "本地知识库暂时不可用。",
                reason=qa.RETRIEVAL_INVALID_RESULT,
                config={"retrieval_calls": 0, "corpus": "local"},
            )


class RemoteKnowledgeSearchBackend:
    """只读服务器文献库：请求体只含查询与检索参数，不含任何本地资料。"""

    name = "remote"

    def __init__(self, settings: Any, *, timeout: float = 60.0) -> None:
        """保存设置视图与 HTTP 超时。"""
        self.settings = settings
        self.timeout = timeout

    def search(
        self, request: SearchRequest, *, reranker: qa.Reranker | None = None
    ) -> qa.EvidenceRetrieval:
        """调用服务器只读接口；401/429/网络失败各自明确，不切换后端。"""
        settings = self.settings.get()
        base = settings.remote_url.rstrip("/")
        if not base:
            return qa.EvidenceRetrieval.failed(
                "尚未配置知识服务器地址。",
                reason=RETRIEVAL_NETWORK,
                config={"retrieval_calls": 0, "corpus": "server", "backend": "remote"},
            )
        if not settings.remote_token:
            return qa.EvidenceRetrieval.failed(
                "尚未配置知识令牌。",
                reason=RETRIEVAL_UNAUTHORIZED,
                config={"retrieval_calls": 0, "corpus": "server", "backend": "remote"},
            )
        payload = {
            "query": request.query,
            "scope": request.scope,
            "max_evidence": request.max_evidence,
            "cursor": request.cursor,
            "sources_only": request.sources_only,
            "source_id": request.source_id,
        }
        try:
            response = httpx.post(
                f"{base}/api/knowledge/search",
                json=payload,
                headers={"Authorization": f"Bearer {settings.remote_token}"},
                timeout=self.timeout,
            )
        except httpx.HTTPError:
            return qa.EvidenceRetrieval.failed(
                "无法连接知识服务器。",
                reason=RETRIEVAL_NETWORK,
                config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
            )
        if response.status_code in (401, 403):
            return qa.EvidenceRetrieval.failed(
                "知识令牌无效或已撤销。",
                reason=RETRIEVAL_UNAUTHORIZED,
                config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
            )
        if response.status_code == 429:
            return qa.EvidenceRetrieval.failed(
                "知识检索请求过于频繁，请稍后再试。",
                reason=RETRIEVAL_RATE_LIMITED,
                config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
            )
        if response.status_code >= 500:
            return qa.EvidenceRetrieval.failed(
                "知识服务器暂时不可用。",
                reason=qa.RETRIEVAL_SERVICE_FAILURE,
                config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
            )
        if response.status_code == 400:
            return qa.EvidenceRetrieval.failed(
                "检索游标无效，请重新开始检索。",
                reason=qa.RETRIEVAL_INVALID_CURSOR,
                config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
            )
        if response.status_code != 200:
            return qa.EvidenceRetrieval.failed(
                "知识服务器返回了无法识别的结果。",
                reason=qa.RETRIEVAL_INVALID_RESULT,
                config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
            )
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return qa.EvidenceRetrieval.failed(
                "知识服务器返回了无法识别的结果。",
                reason=qa.RETRIEVAL_INVALID_RESULT,
                config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
            )
        return _retrieval_from_envelope(body)


class SelectableKnowledgeSearchBackend:
    """按用户设置选择 local / remote / off；失败时不静默切到其他后端。"""

    name = "selectable"

    def __init__(self, settings: Any, backends: dict[str, KnowledgeSearchBackend]) -> None:
        """绑定可热更新的设置与各后端实现。"""
        self.settings = settings
        self.backends = backends
        self.off = OffKnowledgeSearchBackend()

    def search(
        self, request: SearchRequest, *, reranker: qa.Reranker | None = None
    ) -> qa.EvidenceRetrieval:
        """只调用当前选定的后端。"""
        name = getattr(self.settings, "backend", "off")
        backend = self.backends.get(name, self.off)
        result = backend.search(request, reranker=reranker)
        result.config.setdefault("backend", name)
        return result


def envelope_from_retrieval(
    request: SearchRequest, retrieval: qa.EvidenceRetrieval
) -> dict[str, Any]:
    """把检索结果装配成对话工具/只读 API 共用的稳定响应包。"""
    if retrieval.error is not None:
        if retrieval.error.reason == qa.RETRIEVAL_INVALID_CURSOR:
            return _error(
                request,
                "invalid_cursor",
                retrieval.error.message,
                retrieval=retrieval,
            )
        if retrieval.error.reason == RETRIEVAL_DISABLED:
            return _error(
                request,
                "knowledge_disabled",
                retrieval.error.message,
                retrieval=retrieval,
            )
        if retrieval.error.reason == RETRIEVAL_UNAUTHORIZED:
            return _error(
                request,
                "knowledge_unauthorized",
                retrieval.error.message,
                retrieval=retrieval,
            )
        if retrieval.error.reason == RETRIEVAL_RATE_LIMITED:
            return _error(
                request,
                "knowledge_rate_limited",
                retrieval.error.message,
                retrieval=retrieval,
            )
        return _error(
            request,
            "knowledge_unavailable",
            "知识检索服务暂时不可用，请稍后重试。",
            retrieval=retrieval,
        )
    result = {
        "status": "success",
        "type": "knowledge_evidence",
        "query": request.query,
        "scope": request.scope,
        "evidence": retrieval.evidence,
        "sources": retrieval.sources,
        "untraceable": retrieval.untraceable,
        "evidence_count": len(retrieval.evidence),
        "source_count": len(retrieval.sources),
        "has_more": retrieval.has_more,
        "next_cursor": retrieval.next_cursor,
        "coverage_message": retrieval.coverage_message,
        "source_id": request.source_id or "",
        "rerank_status": retrieval.rerank_status,
        "retrieval_status": "no_results" if retrieval.no_results else "success",
        "corpus": retrieval.config.get("corpus", "server"),
        "kb_version": retrieval.config.get("kb_version", KNOWLEDGE_KB_VERSION),
        "message": retrieval.coverage_message
        or ("" if retrieval.evidence else "当前知识库没有检索到相关证据。"),
        "continue_tool_loop": True,
    }
    if not retrieval.evidence and not (request.sources_only and retrieval.sources):
        result["outcome"] = "insufficient_evidence"
    return result


def _error(
    request: SearchRequest,
    outcome: str,
    message: str,
    *,
    retrieval: qa.EvidenceRetrieval,
) -> dict[str, Any]:
    """错误响应不带 evidence 键，避免模型把失败当空结果。"""
    payload = {
        "status": "error",
        "type": "knowledge_evidence",
        "query": request.query,
        "scope": request.scope,
        "evidence_count": 0,
        "source_count": 0,
        "outcome": outcome,
        "message": message,
        "corpus": retrieval.config.get("corpus", "server"),
        "continue_tool_loop": True,
    }
    if retrieval.error is not None and retrieval.error.reason:
        payload["retrieval_error_reason"] = retrieval.error.reason
    return payload


def _retrieval_from_envelope(payload: dict[str, Any]) -> qa.EvidenceRetrieval:
    """把服务器只读 API 的响应还原为检索结果。"""
    if payload.get("status") == "error":
        outcome = str(payload.get("outcome") or "")
        reason = {
            "knowledge_unauthorized": RETRIEVAL_UNAUTHORIZED,
            "knowledge_rate_limited": RETRIEVAL_RATE_LIMITED,
            "invalid_cursor": qa.RETRIEVAL_INVALID_CURSOR,
        }.get(outcome, qa.RETRIEVAL_SERVICE_FAILURE)
        return qa.EvidenceRetrieval.failed(
            str(payload.get("message") or "知识服务器暂时不可用。"),
            reason=reason,
            config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
        )
    evidence = payload.get("evidence")
    sources = payload.get("sources")
    if (
        payload.get("status") != "success"
        or not isinstance(evidence, list)
        or not isinstance(sources, list)
    ):
        return qa.EvidenceRetrieval.failed(
            "知识服务器返回了无法识别的结果。",
            reason=qa.RETRIEVAL_INVALID_RESULT,
            config={"retrieval_calls": 1, "corpus": "server", "backend": "remote"},
        )
    config = {"retrieval_calls": 1, "corpus": "server", "backend": "remote"}
    if payload.get("kb_version"):
        config["kb_version"] = str(payload["kb_version"])
    return qa.EvidenceRetrieval(
        evidence=evidence,
        sources=sources,
        untraceable=int(payload.get("untraceable") or 0),
        config=config,
        no_results=payload.get("retrieval_status") == "no_results",
        has_more=bool(payload.get("has_more")),
        next_cursor=str(payload.get("next_cursor") or ""),
        coverage_message=str(payload.get("coverage_message") or ""),
        rerank_status=str(payload.get("rerank_status") or "disabled"),
    )
