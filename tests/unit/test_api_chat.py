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
from src.control.agent_runtime import (
    ANSWER_INCOMPLETE_MESSAGE,
    COMPARISON_GOAL_CLARIFICATION_QUESTION,
    COMPARISON_GOAL_CLARIFICATION_SIGNAL,
    AgentRuntime,
)
from src.ui.session_store import SessionStore
from tests.unit.fakes import FakeAgent, FakeRuntime
from tests.unit.test_agent_runtime import FakeWM, _claims_block, _evidence_result
from tests.unit.test_agent_runtime_streaming import (
    FakeStreamLLM,
    _text_chunk,
    _tool_chunk,
)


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

    assert {key: events[0][key] for key in ("type", "name", "phase", "label")} == {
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

    assert events[-1]["type"] == "error"
    assert events[-1]["message"] == "知识库炸了"
    assert events[-1]["retryable"] is True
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

    assert events[0]["type"] == "delta"
    assert (events[0]["text"], events[0]["source"]) == ("先分析", "reasoning")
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


def test_discussion_flag_reaches_runtime(client):
    sid = _new_session(client)
    runtime = FakeRuntime()
    client.app.state.agent.agent_runtime = runtime

    response, _ = _stream_body(
        client, {"session_id": sid, "prompt": "比较候选方法", "discussion": True}
    )

    assert response.status_code == 200
    assert runtime.calls[0]["discussion"] is True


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


def test_discussion_length_persists_prompt_evidence_and_resume(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """真实运行器与 POST /api/chat 的截断终态在 SSE、历史与回放中一致。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeStreamLLM(
        [
            [
                _text_chunk("检索前草稿 [E1]"),
                _tool_chunk(0, "c1", "search_knowledge", '{"query": "TP53"}'),
            ],
            [_text_chunk("结论 [E1],", finish_reason="length")],
        ]
    )
    runtime = AgentRuntime(
        llm_client=llm,
        model="fake-model",
        workflow_manager=FakeWM({"search_knowledge": _evidence_result()}),
    )
    client.app.state.agent.agent_runtime = runtime
    sid = _new_session(client)

    response, events = _stream_body(
        client,
        {"session_id": sid, "prompt": "讨论方法", "discussion": True},
    )

    assert response.status_code == 200
    content_deltas = [
        event["text"]
        for event in events
        if event.get("type") == "delta" and event.get("source") != "reasoning"
    ]
    assert content_deltas == [ANSWER_INCOMPLETE_MESSAGE]
    assert "检索前草稿 [E1]" not in response.text
    assert "结论 [E1]" not in response.text
    done = events[-1]
    assert done["type"] == "done"
    assert done["message"]["content"] == ANSWER_INCOMPLETE_MESSAGE
    package = done["message"]["results"]["knowledge_evidence"]
    assert package["outcome"] == "answer_incomplete"
    assert package["evidence"][0]["evidence_id"] == "E1"
    assert package["sources"]
    assert package["citations"] == []
    assert package["claims"] == []

    stored = SessionStore().get_messages(sid)
    assert stored[-1]["content"] == ANSWER_INCOMPLETE_MESSAGE
    assert stored[-1]["results"]["knowledge_evidence"] == package
    restored = client.get(f"/api/sessions/{sid}/messages?restore=1").json()
    assert restored["messages"][-1]["content"] == ANSWER_INCOMPLETE_MESSAGE
    _, replayed = _resume(client, response.headers["x-turn-id"])
    assert replayed == events


def test_discussion_comparison_clarification_persists_and_continues_after_answer(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """固定追问经真实 ASGI 落库、可回放，用户回答后同一会话恢复检索。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    signal = COMPARISON_GOAL_CLARIFICATION_SIGNAL
    question = COMPARISON_GOAL_CLARIFICATION_QUESTION
    answer = "条件比较可用分组检验 [E1]" + _claims_block("E1")
    llm = FakeStreamLLM(
        [
            [
                _text_chunk(signal[:12]),
                _text_chunk(signal[12:], finish_reason="stop"),
            ],
            [_tool_chunk(0, "c1", "search_knowledge", '{"query": "条件比较"}')],
            [_text_chunk(answer)],
        ]
    )
    runtime = AgentRuntime(
        llm_client=llm,
        model="fake-model",
        workflow_manager=FakeWM({"search_knowledge": _evidence_result()}),
    )
    client.app.state.agent.agent_runtime = runtime
    sid = _new_session(client)

    response, events = _stream_body(
        client,
        {"session_id": sid, "prompt": "这两组细胞怎么比较", "discussion": True},
    )

    assert response.status_code == 200
    assert [event["type"] for event in events] == ["delta", "done"]
    assert [event["text"] for event in events if event["type"] == "delta"] == [question]
    done = events[-1]["message"]
    assert done["content"] == question
    assert "knowledge_evidence" not in (done.get("results") or {})
    stored = SessionStore().get_messages(sid)
    assert [(message["role"], message["content"]) for message in stored] == [
        ("user", "这两组细胞怎么比较"),
        ("assistant", question),
    ]
    assert "knowledge_evidence" not in (stored[-1].get("results") or {})
    restored = client.get(f"/api/sessions/{sid}/messages?restore=1").json()
    assert restored["messages"][-1]["content"] == question
    _, replayed = _resume(client, response.headers["x-turn-id"])
    assert replayed == events
    assert runtime.workflow_manager.calls == []

    second_prompt = "比较同一细胞类型在不同条件下的表达"
    _, second_events = _stream_body(
        client,
        {"session_id": sid, "prompt": second_prompt, "discussion": True},
    )

    second_content = "".join(
        event["text"]
        for event in second_events
        if event.get("type") == "delta" and event.get("source") != "reasoning"
    )
    assert second_content == "条件比较可用分组检验 [E1]"
    assert second_events[-1]["message"]["results"]["knowledge_evidence"]["outcome"] == (
        "supported_answer"
    )
    assert [call[0] for call in runtime.workflow_manager.calls] == ["search_knowledge"]
    continued_messages = llm.calls[1]["messages"]
    assert {"role": "assistant", "content": question} in continued_messages
    assert continued_messages[-1] == {"role": "user", "content": second_prompt}


def test_discussion_unsupported_claims_persist_without_answer_or_saveable_text(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """合法编号但没有支撑论断时，SSE、历史和回放都不能留下模型正文。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeStreamLLM(
        [
            [_tool_chunk(0, "c1", "search_knowledge", '{"query": "TP53"}')],
            [_text_chunk("这些片段不支持所问结论 [E1]。", finish_reason="stop")],
        ]
    )
    runtime = AgentRuntime(
        llm_client=llm,
        model="fake-model",
        workflow_manager=FakeWM({"search_knowledge": _evidence_result()}),
    )
    client.app.state.agent.agent_runtime = runtime
    sid = _new_session(client)

    response, events = _stream_body(
        client,
        {"session_id": sid, "prompt": "讨论方法", "discussion": True},
    )

    assert response.status_code == 200
    content_deltas = [
        event["text"]
        for event in events
        if event.get("type") == "delta" and event.get("source") != "reasoning"
    ]
    done = events[-1]
    message = done["message"]
    assert done["type"] == "done"
    assert "没有足以支撑回答的论断" in message["content"]
    assert content_deltas == [message["content"]]
    assert "这些片段不支持" not in response.text
    package = message["results"]["knowledge_evidence"]
    assert package["outcome"] == "insufficient_evidence"
    assert package["evidence"][0]["evidence_id"] == "E1"
    assert package["sources"]
    assert package["citations"] == []
    assert package["claims"] == []

    stored = SessionStore().get_messages(sid)
    assert stored[-1]["content"] == message["content"]
    assert stored[-1]["results"]["knowledge_evidence"] == package
    restored = client.get(f"/api/sessions/{sid}/messages?restore=1").json()
    assert restored["messages"][-1]["content"] == message["content"]
    _, replayed = _resume(client, response.headers["x-turn-id"])
    assert replayed == events


def test_search_turn_streams_reasoning_with_source(client):
    """检索轮沿用流式思考增量，但正文只由 done 携带。"""
    sid = _new_session(client)
    runtime = FakeRuntime(events=[{"type": "delta", "text": "先核对证据", "source": "reasoning"}])
    client.app.state.agent.agent_runtime = runtime

    events = _stream(client, sid, "TP53 的功能是什么？")

    assert events[0]["type"] == "delta"
    assert (events[0]["text"], events[0]["source"]) == ("先核对证据", "reasoning")
    assert events[-1]["type"] == "done"
    assert "先核对证据" not in events[-1]["message"]["content"]
    stored = SessionStore().get_messages(sid)
    assert stored[-1]["content"] == "回答"


def test_route_wires_auto_name_hook_to_first_turn(client):
    """`/api/chat` 必须把自动命名挂到 run_turn，而不是只在单元测试里手工注入。"""

    class _Completions:
        def create(self, **kwargs):
            message = type("Message", (), {"content": "PBMC 质控"})()
            choice = type(
                "Choice",
                (),
                {"message": message, "finish_reason": "length"},
            )()
            return type("Response", (), {"choices": [choice]})()

    class _LLM:
        def __init__(self):
            self.chat = type("Chat", (), {"completions": _Completions()})()

    client.app.state.agent.llm_client = _LLM()
    client.app.state.agent.llm_model = "m1"
    sid = _new_session(client)

    events = _stream(client, sid, "帮我做 PBMC 质控")

    session = SessionStore().get_session(sid)
    assert (session["title"], session["title_source"]) == ("PBMC 质控", "model")
    assert events[-1]["message"]["content"] == "回答"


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


def test_research_context_injected_with_discussion(client):
    project_id, sid = _project_session(client)
    runtime = FakeRuntime(
        default={"status": "success", "type": "general_response", "message": "回答"}
    )
    client.app.state.agent.agent_runtime = runtime
    selection = {"project_id": project_id, "version": 1, "fields": ["species"]}

    response, events = _stream_body(
        client,
        {
            "session_id": sid,
            "prompt": "解释数据",
            "research_context": selection,
            "discussion": True,
        },
    )

    assert response.status_code == 200
    assert events[-1]["type"] == "done"
    assert runtime.calls[0]["discussion"] is True
    assert "物种：人" in runtime.calls[0]["research_context"]
    assert "肝" not in runtime.calls[0]["research_context"]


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


def _resume(client, turn_id: str, after: int = 0):
    response = client.get(f"/api/chat/turns/{turn_id}", params={"after": after})
    return response, [
        json.loads(line[len("data: ") :])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]


def test_turn_id_is_stable_and_replay_does_not_rerun(client):
    sid = _new_session(client)
    runtime = FakeRuntime(events=[{"type": "delta", "text": "答"}])
    client.app.state.agent.agent_runtime = runtime
    body = {"session_id": sid, "prompt": "问题", "submission_id": "sub-1"}

    first, events = _stream_body(client, body)
    second, replayed = _stream_body(client, body)

    turn_id = first.headers["x-turn-id"]
    assert second.headers["x-turn-id"] == turn_id
    assert [event["type"] for event in events] == ["delta", "done"]
    assert replayed == events
    assert len(runtime.calls) == 1
    assert len(SessionStore().get_messages(sid)) == 2


def test_same_submission_with_different_prompt_is_409(client):
    sid = _new_session(client)
    _stream_body(client, {"session_id": sid, "prompt": "第一版", "submission_id": "sub-2"})

    response, _ = _stream_body(
        client, {"session_id": sid, "prompt": "第二版", "submission_id": "sub-2"}
    )

    assert response.status_code == 409
    assert "内容不一致" in response.json()["detail"]


def test_evicted_submission_returns_410_without_rerun(client, monkeypatch):
    """回合被保留窗口淘汰后，同身份重试不能悄悄再跑一次模型。"""
    from src.api import turn_registry as registry_module

    monkeypatch.setattr(registry_module, "MAX_FINISHED_TURNS", 1)
    sid = _new_session(client)
    runtime = FakeRuntime()
    client.app.state.agent.agent_runtime = runtime
    _stream_body(client, {"session_id": sid, "prompt": "问题", "submission_id": "late"})
    _stream_body(client, {"session_id": sid, "prompt": "另一问", "submission_id": "other"})
    calls = len(runtime.calls)

    response, _ = _stream_body(
        client, {"session_id": sid, "prompt": "问题", "submission_id": "late"}
    )

    assert response.status_code == 410
    assert "已保存" in response.json()["detail"]
    assert len(runtime.calls) == calls


def test_resume_replays_after_cursor_without_persisting(client):
    sid = _new_session(client)
    client.app.state.agent.agent_runtime = FakeRuntime(
        events=[{"type": "delta", "text": "一"}, {"type": "delta", "text": "二"}]
    )
    first, events = _stream_body(client, {"session_id": sid, "prompt": "问题"})
    turn_id = first.headers["x-turn-id"]

    response, resumed = _resume(client, turn_id, after=1)

    assert response.status_code == 200
    assert [event["cursor"] for event in events] == [1, 2, 3]
    assert [event["cursor"] for event in resumed] == [2, 3]
    assert len(SessionStore().get_messages(sid)) == 2


def test_resume_rejects_expired_or_unknown_turn(client):
    unknown, _ = _resume(client, "does-not-exist")
    assert unknown.status_code == 410
    assert "已保存" in unknown.json()["detail"]

    sid = _new_session(client)
    first, _ = _stream_body(client, {"session_id": sid, "prompt": "问题"})
    from src.api.turn_registry import turn_registry

    turn = turn_registry.get(first.headers["x-turn-id"])
    turn.trimmed_before = 5
    expired, _ = _resume(client, turn.turn_id, after=0)
    assert expired.status_code == 410


def test_resume_rejects_turn_from_another_workspace(client):
    sid = _new_session(client)
    first, _ = _stream_body(client, {"session_id": sid, "prompt": "问题"})

    other = TestClient(create_app(FakeAgent()))
    response, _ = _resume(other, first.headers["x-turn-id"])

    assert response.status_code == 404


def test_stop_turn_is_idempotent_and_only_affects_that_turn(client):
    sid = _new_session(client)
    first, events = _stream_body(client, {"session_id": sid, "prompt": "问题"})
    turn_id = first.headers["x-turn-id"]

    stopped = client.post(f"/api/chat/turns/{turn_id}/stop", json={"session_id": sid})
    again = client.post(f"/api/chat/turns/{turn_id}/stop", json={"session_id": sid})

    assert stopped.status_code == 200 and stopped.json()["stopped"] is True
    assert again.status_code == 200
    assert events[-1]["type"] == "done"


def test_stop_turn_requires_matching_session(client):
    sid = _new_session(client)
    first, _ = _stream_body(client, {"session_id": sid, "prompt": "问题"})

    response = client.post(
        f"/api/chat/turns/{first.headers['x-turn-id']}/stop", json={"session_id": "other"}
    )

    assert response.status_code == 404


def test_restart_makes_previous_turn_unrecoverable(client):
    sid = _new_session(client)
    first, _ = _stream_body(client, {"session_id": sid, "prompt": "问题"})
    turn_id = first.headers["x-turn-id"]

    with TestClient(create_app(FakeAgent())):
        pass

    response, _ = _resume(client, turn_id)
    assert response.status_code == 410


class _GatedRuntime:
    """发出首条事件后阻塞，直到测试放行；用于验证停止与断线语义。"""

    def __init__(self, started: threading.Event, release: threading.Event):
        self.started = started
        self.release = release
        self.calls: list[dict[str, Any]] = []

    def execute(
        self,
        user_input,
        context=None,
        on_event=None,
        research_context=None,
        cluster_context=None,
        knowledge_backend=None,
        knowledge_unavailable=None,
        discussion: bool = False,
    ):
        self.calls.append(
            {
                "user_input": user_input,
                "context": context,
                "discussion": discussion,
            }
        )
        if on_event is not None and not on_event({"type": "delta", "text": "半截"}):
            return {"status": "aborted", "type": "general_response", "message": "已中断"}
        self.started.set()
        self.release.wait(10)
        if on_event is not None and not on_event({"type": "delta", "text": "续"}):
            return {"status": "aborted", "type": "general_response", "message": "已中断"}
        return {"status": "success", "type": "general_response", "message": "完整回答"}


def _wait_for_messages(sid: str, count: int) -> list[dict[str, Any]]:
    for _ in range(200):
        stored = SessionStore().get_messages(sid)
        if len(stored) >= count:
            return stored
        threading.Event().wait(0.05)
    return SessionStore().get_messages(sid)


def test_stop_mid_turn_ends_with_done_and_keeps_partial(client):
    started, release = threading.Event(), threading.Event()
    client.app.state.agent.agent_runtime = _GatedRuntime(started, release)
    sid = _new_session(client)

    with client.stream("POST", "/api/chat", json={"session_id": sid, "prompt": "问题"}) as response:
        turn_id = response.headers["x-turn-id"]
        first = next(line for line in response.iter_lines() if line.startswith("data: "))
        assert json.loads(first[len("data: ") :])["type"] == "delta"
        assert started.wait(10)
        assert (
            client.post(f"/api/chat/turns/{turn_id}/stop", json={"session_id": sid}).status_code
            == 200
        )
        release.set()

    stored = _wait_for_messages(sid, 2)
    assert [m["content"] for m in stored] == ["问题", "半截\n\n（已中断）"]
    resumed, events = _resume(client, turn_id, after=1)
    assert resumed.status_code == 200
    assert events[-1]["type"] == "done"
    assert events[-1]["message"]["content"] == "半截\n\n（已中断）"


def test_client_disconnect_does_not_abort_turn(client):
    started, release = threading.Event(), threading.Event()
    runtime = _GatedRuntime(started, release)
    client.app.state.agent.agent_runtime = runtime
    sid = _new_session(client)

    with client.stream("POST", "/api/chat", json={"session_id": sid, "prompt": "问题"}) as response:
        turn_id = response.headers["x-turn-id"]
        next(line for line in response.iter_lines() if line.startswith("data: "))
        assert started.wait(10)

    release.set()
    assert [m["content"] for m in _wait_for_messages(sid, 2)] == ["问题", "完整回答"]
    resumed, events = _resume(client, turn_id, after=1)
    assert resumed.status_code == 200
    assert events[-1]["message"]["content"] == "完整回答"


def test_archive_blocked_while_turn_generating_and_allowed_after(client):
    """普通回合生成期间会话锁仍占着：归档 409，worker 收尾后可归档；同提交快路不受影响。"""
    started, release = threading.Event(), threading.Event()
    client.app.state.agent.agent_runtime = _GatedRuntime(started, release)
    sid = _new_session(client)
    body = {"session_id": sid, "prompt": "问题", "submission_id": "sub-archive-gate"}

    with client.stream("POST", "/api/chat", json=body) as response:
        turn_id = response.headers["x-turn-id"]
        next(line for line in response.iter_lines() if line.startswith("data: "))
        assert started.wait(10)

        # 同一提交身份的重复请求走锁前快路，原样回放同一回合。
        with client.stream("POST", "/api/chat", json=body) as replay:
            assert replay.status_code == 200
            assert replay.headers["x-turn-id"] == turn_id

        blocked = client.patch(f"/api/sessions/{sid}", json={"archived": True})
        assert blocked.status_code == 409
        assert "进行" in blocked.json()["detail"]
        release.set()

    _wait_for_messages(sid, 2)
    allowed = client.patch(f"/api/sessions/{sid}", json={"archived": True})
    assert allowed.status_code == 200
    assert allowed.json()["session"]["archived_at"]


def test_every_event_carries_monotonic_cursor_and_turn_header(client):
    """SSE 契约：X-Turn-Id 稳定，事件游标从 1 起严格递增且只出现在响应体。"""
    sid = _new_session(client)
    client.app.state.agent.agent_runtime = FakeRuntime(
        events=[
            {"type": "delta", "text": "一"},
            {"type": "tool_status", "name": "run_analysis", "phase": "start"},
        ]
    )

    first, events = _stream_body(client, {"session_id": sid, "prompt": "问题"})

    assert first.headers["x-turn-id"]
    assert [event["cursor"] for event in events] == list(range(1, len(events) + 1))
