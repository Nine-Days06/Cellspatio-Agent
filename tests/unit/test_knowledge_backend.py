"""远程只读检索后端的 HTTP 失败分类。"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from src.knowledge.backend import (
    RETRIEVAL_NETWORK,
    RETRIEVAL_RATE_LIMITED,
    RETRIEVAL_UNAUTHORIZED,
    RemoteKnowledgeSearchBackend,
    SearchRequest,
    envelope_from_retrieval,
)
from src.knowledge.qa import (
    RETRIEVAL_INVALID_CURSOR,
    RETRIEVAL_INVALID_RESULT,
    RETRIEVAL_SERVICE_FAILURE,
)
from src.knowledge.settings import KnowledgeSettings


class _Settings:
    def __init__(self) -> None:
        self.settings = KnowledgeSettings(backend="remote", remote_url="https://kb.example")
        self.settings.set_remote_token("kb_secret")

    def get(self) -> KnowledgeSettings:
        return self.settings


def _search(monkeypatch, response) -> object:
    monkeypatch.setattr("src.knowledge.backend.httpx.post", lambda *args, **kwargs: response)
    return RemoteKnowledgeSearchBackend(_Settings()).search(SearchRequest(query="q"))


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, RETRIEVAL_UNAUTHORIZED),
        (429, RETRIEVAL_RATE_LIMITED),
        (503, RETRIEVAL_SERVICE_FAILURE),
    ],
)
def test_http_status_maps_to_reason(monkeypatch, status: int, reason: str) -> None:
    response = SimpleNamespace(status_code=status, json=lambda: {})
    result = _search(monkeypatch, response)
    assert result.error is not None
    assert result.error.reason == reason


def test_malformed_success_payload_is_invalid_result(monkeypatch) -> None:
    response = SimpleNamespace(
        status_code=200,
        json=lambda: {"status": "success", "evidence": {}, "sources": []},
    )
    result = _search(monkeypatch, response)
    assert result.error is not None
    assert result.error.reason == RETRIEVAL_INVALID_RESULT


def test_success_payload_returns_evidence(monkeypatch) -> None:
    response = SimpleNamespace(
        status_code=200,
        json=lambda: {
            "status": "success",
            "evidence": [{"evidence_id": "E1", "content": "evidence"}],
            "sources": [],
            "has_more": False,
            "kb_version": "42",
        },
    )
    result = _search(monkeypatch, response)
    assert result.error is None
    assert result.evidence[0]["evidence_id"] == "E1"
    assert result.config["kb_version"] == "42"
    assert envelope_from_retrieval(SearchRequest(query="q"), result)["kb_version"] == "42"


def test_timeout_is_network_failure(monkeypatch) -> None:
    def raise_timeout(*args, **kwargs):
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr("src.knowledge.backend.httpx.post", raise_timeout)
    result = RemoteKnowledgeSearchBackend(_Settings()).search(SearchRequest(query="q"))
    assert result.error is not None
    assert result.error.reason == RETRIEVAL_NETWORK


def test_bad_cursor_reports_invalid_cursor(monkeypatch) -> None:
    response = SimpleNamespace(status_code=400, json=lambda: {})
    result = _search(monkeypatch, response)
    assert result.error is not None
    assert result.error.reason == RETRIEVAL_INVALID_CURSOR
