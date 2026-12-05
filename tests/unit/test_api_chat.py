"""POST /api/chat：SSE 事件序列、404 / 409、error 事件；协作式中止链路由 T1/T3 分层覆盖。"""

from __future__ import annotations

import json
import threading
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from src.api import session_locks
from src.api.app import create_app
from src.api.chat_service import session_lock
from src.ui.session_store import SessionStore
from tests.unit.fakes import FakeAgent, FakeRuntime


@pytest.fixture
def client():
    return TestClient(create_app(FakeAgent()))


def _new_session(client) -> str:
    return client.post("/api/sessions", json={}).json()["session"]["id"]


def _stream(client, session_id: str, prompt: str):
    response = client.post("/api/chat", json={"session_id": session_id, "prompt": prompt})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.text.endswith("\n\n")
    return [
        json.loads(line[len("data: ") :])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def _stream_body(client: TestClient, body: dict[str, Any]) -> tuple[Response, list[dict[str, Any]]]:
    response = client.post("/api/chat", json=body)
    return response, [
        json.loads(line[len("data: ") :])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def _project_session(client) -> tuple[str, str]:
    project = client.post("/api/projects", json={"label": "研究项目"}).json()["project"]
    session = client.post("/api/sessions", json={"project_id": project["id"]}).json()["session"]
    client.put(
        f"/api/projects/{project['id']}/background",
        json={"species": "人", "tissue": "肝", "research_question": "比较两组"},
    )
    return project["id"], session["id"]


def test_stream_emits_user_message_and_done_sequence(client):
    sid = _new_session(client)
    app = client.app
    app.state.agent.agent_runtime = FakeRuntime(
        events=[{"type": "delta", "text": "TP53 "}, {"type": "delta", "text": "是抑癌基因"}],
        default={
            "status": "success",
            "type": "knowledge_response",
            "response": "TP53 是抑癌基因",
            "references": [],
        },
    )

    events = _stream(client, sid, "TP53 的作用？")

    assert [e["type"] for e in events] == ["delta", "delta", "done"]
    assert "".join(e["text"] for e in events[:2]) == "TP53 是抑癌基因"
    stored = SessionStore().get_messages(sid)
    assert [m["role"] for m in stored] == ["user", "assistant"]
    assert events[-1]["message_id"] == stored[-1]["id"]


def test_stream_emits_tool_status_with_label(client):
    sid = _new_session(client)
    client.app.state.agent.agent_runtime = FakeRuntime(
        events=[{"type": "tool_status", "name": "run_analysis", "phase": "start"}],
        default={"status": "success", "message": "分析完成", "results": None},
    )

    events = _stream(client, sid, "做差异表达")

    assert events[0] == {
        "type": "tool_status",
        "name": "run_analysis",
        "phase": "start",
        "label": "运行分析",
    }


def test_stream_emits_confirm_card_for_script_branch(client):
    sid = _new_session(client)
    client.app.state.agent.agent_runtime = FakeRuntime(
        default={
            "status": "needs_script_confirmation",
            "message": "已生成 R 脚本",
            "script": "library(DESeq2)",
            "analysis_type": "differential_expression",
            "params": {},
        }
    )

    events = _stream(client, sid, "做差异表达")

    assert [e["type"] for e in events] == ["confirm_card", "done"]
    assert events[0]["kind"] == "script"
    assert events[0]["payload"]["script"] == "library(DESeq2)"


def test_unknown_session_returns_404(client):
    assert client.post("/api/chat", json={"session_id": "nope", "prompt": "hi"}).status_code == 404
    # 404 在抢锁之前返回，不应创建锁条目
    assert "nope" not in session_locks._locks


def test_unverified_qc_keeps_artifact_references_without_pending_script(client):
    sid = _new_session(client)
    evidence = {
        "qc": {"cells": 2700, "scientific_status": "unreviewed"},
        "qc_artifacts": {"cell_qc.csv": "D:/local/cell_qc.csv"},
    }
    client.app.state.agent.agent_runtime = FakeRuntime(
        default={
            "status": "needs_confirmation",
            "type": "analysis",
            "analysis_type": "single_cell",
            "stage": "qc_review",
            "message": "QC 等待科学审阅",
            "results": evidence,
        }
    )
    events = _stream(client, sid, "单细胞 QC")
    assert [event["type"] for event in events] == ["done"]
    restored = client.get(f"/api/sessions/{sid}/messages?restore=1").json()
    last = restored["messages"][-1]
    assert last["results"] == {"qc_artifacts": evidence["qc_artifacts"]}
    assert "QC 会话关联失败" in last["content"]
    assert last["pending_script"] is None and restored["pending_script"] is None
    assert "分析完成" not in last["content"]


def test_concurrent_generation_on_same_session_returns_409(client):
    sid = _new_session(client)
    lock = session_lock(sid)
    assert lock.acquire(blocking=False) is True
    try:
        response = client.post("/api/chat", json={"session_id": sid, "prompt": "hi"})
    finally:
        lock.release()

    assert response.status_code == 409
    # 文案与 confirm / delete 端点统一（不特指生成任务）
    assert response.json()["detail"] == "该会话已有任务在进行"


def test_lock_is_released_after_stream_completes(client):
    sid = _new_session(client)

    _stream(client, sid, "hi")

    assert session_lock(sid).acquire(blocking=False) is True
    session_lock(sid).release()


def test_thread_start_failure_releases_lock(monkeypatch):
    """M5：acquire 成功到 Thread.start 之间抛异常，锁不得泄漏成永久 409。"""
    client = TestClient(create_app(FakeAgent()), raise_server_exceptions=False)
    sid = _new_session(client)

    real_start = threading.Thread.start

    def _boom(self):
        # TestClient 自身的 portal 线程必须正常启动，只让 worker 起不来
        if self.name == "chat-worker":
            raise RuntimeError("thread start failed")
        return real_start(self)

    monkeypatch.setattr(threading.Thread, "start", _boom)

    response = client.post("/api/chat", json={"session_id": sid, "prompt": "hi"})

    assert response.status_code == 500
    # 锁已归还：会话仍可再次抢锁（未泄漏）
    assert session_lock(sid).acquire(blocking=False) is True
    session_lock(sid).release()


def test_stream_combines_delta_tool_status_done_sequence(client):
    """规格 §7：单条流内 delta → tool_status → done 组合序列。"""
    sid = _new_session(client)
    client.app.state.agent.agent_runtime = FakeRuntime(
        events=[
            {"type": "delta", "text": "开始分析。"},
            {"type": "tool_status", "name": "run_analysis", "phase": "start"},
        ],
        default={"status": "success", "message": "分析完成", "results": None},
    )

    events = _stream(client, sid, "做差异表达")

    assert [e["type"] for e in events] == ["delta", "tool_status", "done"]
    assert events[1]["label"] == "运行分析"


def test_runtime_exception_becomes_error_event(client):
    sid = _new_session(client)

    class BoomRuntime:
        def execute(self, user_input, context=None, on_event=None, **kwargs):
            raise RuntimeError("知识库炸了")

    client.app.state.agent.agent_runtime = BoomRuntime()

    events = _stream(client, sid, "问个问题")

    assert events[-1] == {"type": "error", "message": "知识库炸了", "retryable": True}
    # error 事件产生后锁必须已释放，否则后续请求全部 409
    assert session_lock(sid).acquire(blocking=False) is True
    session_lock(sid).release()


def test_user_message_persisted_even_when_runtime_fails(client):
    sid = _new_session(client)

    class BoomRuntime:
        def execute(self, user_input, context=None, on_event=None, **kwargs):
            raise RuntimeError("boom")

    client.app.state.agent.agent_runtime = BoomRuntime()
    _stream(client, sid, "问个问题")

    stored = SessionStore().get_messages(sid)
    assert stored[0]["role"] == "user"
    assert stored[0]["content"] == "问个问题"
    assert len(stored) == 1


def test_partial_answer_persisted_when_runtime_fails_mid_stream(client):
    """运行中途失败时，已推给前端的增量文本必须落库，否则刷新即丢失。"""
    sid = _new_session(client)

    class HalfRuntime:
        def execute(self, user_input, context=None, on_event=None, **kwargs):
            on_event({"type": "delta", "text": "已生成一半"})
            raise RuntimeError("上游超时")

    client.app.state.agent.agent_runtime = HalfRuntime()

    events = _stream(client, sid, "问个问题")

    assert events[-1]["type"] == "error"
    stored = SessionStore().get_messages(sid)
    assert [m["role"] for m in stored] == ["user", "assistant"]
    assert stored[-1]["content"] == "已生成一半"


def test_reasoning_delta_is_not_persisted_as_partial_answer(client):
    """思考增量照常推给前端，但失败落库的正文只能含正式内容。"""
    sid = _new_session(client)

    class HalfRuntime:
        def execute(self, user_input, context=None, on_event=None, **kwargs):
            on_event({"type": "delta", "text": "先分析", "source": "reasoning"})
            on_event({"type": "delta", "text": "正式一半"})
            raise RuntimeError("上游超时")

    client.app.state.agent.agent_runtime = HalfRuntime()

    events = _stream(client, sid, "问个问题")

    assert events[0] == {"type": "delta", "text": "先分析", "source": "reasoning"}
    assert events[-1]["type"] == "error"
    stored = SessionStore().get_messages(sid)
    assert stored[-1]["content"] == "正式一半"


def test_legacy_mode_field_no_longer_selects_a_strict_path(client):
    sid = _new_session(client)
    runtime = FakeRuntime()
    client.app.state.agent.agent_runtime = runtime

    response = client.post(
        "/api/chat", json={"session_id": sid, "prompt": "hi", "mode": "knowledge_qa"}
    )

    assert response.status_code == 200
    assert runtime.calls[0]["user_input"] == "hi"
    assert SessionStore().get_messages(sid)[-1]["results"]["chat_mode"] == "chat"


def test_stream_returns_evidence_package(client, monkeypatch):
    """普通对话按需检索后返回知识证据包。"""
    sid = _new_session(client)
    payload = {
        "status": "success",
        "type": "general_response",
        "outcome": "supported_answer",
        "message": "TP53 参与细胞周期调控 [E1]。",
        "results": {
            "knowledge_evidence": {
                "outcome": "supported_answer",
                "evidence": [],
                "sources": [],
                "claims": [],
                "citations": ["E1"],
            }
        },
    }
    runtime = FakeRuntime(
        results=[payload],
        events=[
            {
                "type": "tool_status",
                "name": "search_knowledge",
                "phase": "start",
                "label": "检索文献",
            }
        ],
    )
    client.app.state.agent.agent_runtime = runtime

    events = _stream(client, sid, "TP53 的功能是什么？")

    assert [event["type"] for event in events] == ["tool_status", "done"]
    assert events[-1]["message"]["results"]["knowledge_evidence"]["citations"] == ["E1"]
    stored = SessionStore().get_messages(sid)
    assert stored[-1]["content"] == "TP53 参与细胞周期调控 [E1]。"


def test_search_turn_streams_reasoning_with_source(client):
    """检索轮沿用流式思考增量，但正文只由 done 携带。"""
    sid = _new_session(client)
    runtime = FakeRuntime(events=[{"type": "delta", "text": "先核对证据", "source": "reasoning"}])
    client.app.state.agent.agent_runtime = runtime

    events = _stream(client, sid, "TP53 的功能是什么？")

    assert events[0] == {"type": "delta", "text": "先核对证据", "source": "reasoning"}
    assert events[-1]["type"] == "done"
    assert "先核对证据" not in events[-1]["message"]["content"]
    stored = SessionStore().get_messages(sid)
    assert stored[-1]["content"] == "回答"


def test_route_wires_auto_name_hook_to_first_turn(client):
    """`/api/chat` 必须把自动命名挂到 run_turn，而不是只在单元测试里手工注入。"""

    class _Completions:
        def create(self, **kwargs):
            message = type("Message", (), {"content": "PBMC 质控"})()
            choice = type("Choice", (), {"message": message})()
            return type("Response", (), {"choices": [choice]})()

    class _LLM:
        def __init__(self):
            self.chat = type("Chat", (), {"completions": _Completions()})()

    client.app.state.agent.llm_client = _LLM()
    client.app.state.agent.llm_model = "m1"
    sid = _new_session(client)

    _stream(client, sid, "帮我做 PBMC 质控")

    session = SessionStore().get_session(sid)
    assert (session["title"], session["title_source"]) == ("PBMC 质控", "model")


def test_research_context_injected_once_without_persisting(client):
    project_id, sid = _project_session(client)
    runtime = FakeRuntime(
        default={"status": "success", "type": "general_response", "message": "回答"}
    )
    client.app.state.agent.agent_runtime = runtime
    selection = {"project_id": project_id, "version": 1, "fields": ["species"]}

    response, events = _stream_body(
        client,
        {"session_id": sid, "prompt": "解释数据", "research_context": selection},
    )
    assert response.status_code == 200
    assert events[-1]["type"] == "done"
    context = runtime.calls[0]["context"]
    assert "research_context" not in context
    assert "物种：人" in runtime.calls[0]["research_context"]
    assert "肝" not in runtime.calls[0]["research_context"]
    assert [m["content"] for m in SessionStore().get_messages(sid)] == ["解释数据", "回答"]

    _stream(client, sid, "继续")
    assert runtime.calls[1]["research_context"] is None


def test_research_context_version_or_project_mismatch_rejects_turn(client):
    project_id, sid = _project_session(client)
    runtime = FakeRuntime()
    client.app.state.agent.agent_runtime = runtime

    stale = _stream_body(
        client,
        {
            "session_id": sid,
            "prompt": "解释数据",
            "research_context": {"project_id": project_id, "version": 0, "fields": ["species"]},
        },
    )[0]
    assert stale.status_code == 409
    assert "版本" in stale.json()["detail"]

    wrong = _stream_body(
        client,
        {
            "session_id": sid,
            "prompt": "解释数据",
            "research_context": {"project_id": "other", "version": 1, "fields": ["species"]},
        },
    )[0]
    assert wrong.status_code == 409
    assert runtime.calls == []
    assert SessionStore().get_messages(sid) == []


def test_research_context_deleted_after_preview_rejects_with_clear_message(client):
    project_id, sid = _project_session(client)
    runtime = FakeRuntime()
    client.app.state.agent.agent_runtime = runtime
    client.delete(f"/api/projects/{project_id}/background")

    response = _stream_body(
        client,
        {
            "session_id": sid,
            "prompt": "解释数据",
            "research_context": {"project_id": project_id, "version": 1, "fields": ["species"]},
        },
    )[0]
    assert response.status_code == 409
    assert "已删除" in response.json()["detail"]
    assert runtime.calls == []
    assert SessionStore().get_messages(sid) == []
