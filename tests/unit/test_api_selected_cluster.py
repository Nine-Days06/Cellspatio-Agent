"""单簇资料预览与一次性注入：只用已校验 marker 产物和当前有效复核。"""

from __future__ import annotations

import json
from typing import Any

from src.api.selected_cluster import endpoint_label, endpoint_version, fingerprint
from tests.unit.fakes import FakeRuntime
from tests.unit.test_api_cluster_candidates import (  # noqa: F401
    annotated,
    gene,
    rows,
)
from tests.unit.test_sc_cluster import (  # noqa: F401
    dimensions_ready,
    execute,
    parent_ready,
    ready,
)
from tests.unit.test_sc_markers import (  # noqa: F401
    cluster_ready,
    marker_outputs,
    marker_ready,
    reviewed_source,
)


def _preview(d, **params: Any):
    query = f"marker_attempt_id={d.maid}&cluster_id=0"
    for key, value in params.items():
        query += f"&{key}={value}"
    return d.client.get(f"{d.base}/clusters/{d.cid}/summary?{query}")


def _selection(preview: dict[str, Any]) -> dict[str, Any]:
    identity = preview["identity"]
    return {
        "project_id": identity["project_id"],
        "session_id": identity["session_id"],
        "run_id": identity["run_id"],
        "cluster_attempt_id": identity["cluster_attempt_id"],
        "marker_attempt_id": identity["marker_attempt_id"],
        "cluster_id": identity["cluster_id"],
        "review_id": identity["review_id"],
        "version": preview["version"],
        "recipient": preview["recipient"],
    }


def _chat(d, **body: Any):
    response = d.client.post("/api/chat", json=body)
    events = [
        json.loads(line[len("data: ") :])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    return response, events


def _answer_runtime(message: str = "回答") -> FakeRuntime:
    return FakeRuntime(
        default={"status": "success", "type": "general_response", "message": message}
    )


def test_preview_returns_identity_summary_version_and_recipient(annotated, gene):  # noqa: F811
    d = annotated
    calls_before = d.executor.execute_script.call_count

    response = _preview(d)

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"identity", "summary", "version", "recipient"}
    identity = body["identity"]
    assert identity["project_id"] == d.pid
    assert identity["session_id"] == d.sid
    assert identity["run_id"] == d.rid
    assert identity["cluster_attempt_id"] == d.cid
    assert identity["marker_attempt_id"] == d.maid
    assert identity["cluster_id"] == "0"
    assert len(identity["review_id"]) == 32
    assert len(body["version"]) == 64
    assert body["summary"].startswith("以下是用户为本轮方法讨论选定的单细胞簇资料")
    assert "聚类簇：0" in body["summary"] and "marker 复核：已接受" in body["summary"]
    assert gene in body["summary"] and "avg_log2FC" in body["summary"]
    assert body["recipient"]["model"] == "fake-model"
    assert len(body["recipient"]["endpoint"]) == 16
    assert "http" not in body["recipient"]["endpoint"]
    assert "endpoint_label" in body["recipient"]
    assert response.headers["Cache-Control"] == "no-store"
    assert "barcode" not in response.text.lower()
    # 预览是只读的，不触发任何额外的 R 调用或阶段推进。
    assert d.executor.execute_script.call_count == calls_before


def test_preview_rejects_rejected_review(annotated, rows):  # noqa: F811
    d = annotated
    revision = d.client.get(d.marker_path).json()["revision"]
    assert (
        d.client.post(
            f"{d.marker_path}/{d.maid}/review",
            json={"decision": "rejected", "revision": revision, "reason": "依据不足"},
        ).status_code
        == 200
    )

    response = _preview(d)

    assert response.status_code == 409
    assert "拒绝" in response.json()["detail"]


def test_chat_injects_exact_preview_once_and_keeps_only_local_binding(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    calls_before = d.executor.execute_script.call_count
    history_before = len(d.store.get_messages(d.sid))

    response, events = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )

    assert response.status_code == 200, response.text
    assert events[-1]["type"] == "done"
    # 实际送入运行时的正是预览正文（SDK 组装前一致）。
    assert runtime.calls[0]["cluster_context"] == preview["summary"]
    assert runtime.calls[0]["discussion"] is True
    stored = d.store.get_messages(d.sid)
    assert len(stored) == history_before + 2
    assert [m["content"] for m in stored[-2:]] == ["讨论这个簇", "回答"]
    binding = stored[-1]["results"]["selected_cluster"]
    assert binding["run_id"] == d.rid and binding["marker_attempt_id"] == d.maid
    assert binding["version"] == preview["version"]
    assert preview["summary"] not in json.dumps(stored, ensure_ascii=False)
    # SSE 与落库口径一致：done 消息同样只带本地绑定。
    assert events[-1]["message"]["results"]["selected_cluster"] == binding
    assert d.executor.execute_script.call_count == calls_before

    # 下一轮不携带该资料。
    _chat(d, session_id=d.sid, prompt="继续", discussion=True)
    assert runtime.calls[1]["cluster_context"] is None


def test_chat_requires_explicit_discussion(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    history_before = len(d.store.get_messages(d.sid))

    response, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        cluster_context=_selection(preview),
    )

    assert response.status_code == 422
    assert "只读方法讨论" in response.json()["detail"]
    assert runtime.calls == []
    assert len(d.store.get_messages(d.sid)) == history_before


def test_chat_rejects_changed_summary_fingerprint(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    selection = _selection(preview) | {"version": "0" * 64}
    history_before = len(d.store.get_messages(d.sid))

    response, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=selection,
    )

    assert response.status_code == 409
    assert "重新预览" in response.json()["detail"]
    assert runtime.calls == []
    assert len(d.store.get_messages(d.sid)) == history_before


def test_chat_rejects_review_invalidated_after_preview(annotated, rows):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    revision = d.client.get(d.marker_path).json()["revision"]
    d.client.post(
        f"{d.marker_path}/{d.maid}/review",
        json={"decision": "rejected", "revision": revision, "reason": "改判"},
    )
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime

    response, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )

    assert response.status_code == 409
    assert "拒绝" in response.json()["detail"]
    assert runtime.calls == []


def test_chat_rejects_foreign_project_or_missing_attempt(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    other = d.store.create_project("另一个项目")

    foreign, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview) | {"project_id": other},
    )
    missing, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview) | {"marker_attempt_id": "unknown"},
    )

    assert foreign.status_code == 409 and "重新预览" in foreign.json()["detail"]
    assert missing.status_code == 409 and "重新预览" in missing.json()["detail"]
    assert runtime.calls == []


def test_chat_replays_same_submission_without_rerun(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    history_before = len(d.store.get_messages(d.sid))
    body = {
        "session_id": d.sid,
        "prompt": "讨论这个簇",
        "discussion": True,
        "submission_id": "sub-cluster",
        "cluster_context": _selection(preview),
    }

    first, events = _chat(d, **body)
    second, replayed = _chat(d, **body)

    assert first.headers["x-turn-id"] == second.headers["x-turn-id"]
    assert replayed == events
    assert len(runtime.calls) == 1
    assert len(d.store.get_messages(d.sid)) == history_before + 2


def test_chat_without_cluster_reference_keeps_original_flow(annotated):  # noqa: F811
    d = annotated
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime

    response, events = _chat(d, session_id=d.sid, prompt="普通问题", discussion=True)

    assert response.status_code == 200 and events[-1]["type"] == "done"
    assert runtime.calls[0]["cluster_context"] is None
    stored = d.store.get_messages(d.sid)
    assert "selected_cluster" not in stored[-1]["results"]


def test_chat_sends_cluster_alongside_research_context(annotated):  # noqa: F811
    d = annotated
    background = d.store.save_project_background(
        d.pid, {"species": "人", "tissue": "肝", "research_question": "比较两组"}
    )
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime

    response, events = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        research_context={
            "project_id": d.pid,
            "version": background["version"],
            "fields": ["species"],
        },
        cluster_context=_selection(preview),
    )

    assert response.status_code == 200 and events[-1]["type"] == "done"
    call = runtime.calls[0]
    assert "物种：人" in call["research_context"] and "肝" not in call["research_context"]
    assert call["cluster_context"] == preview["summary"]
    assert call["discussion"] is True


def test_fingerprint_binds_summary_and_receiver():
    base = {
        "project_id": "p",
        "session_id": "s",
        "run_id": "run-a",
        "cluster_attempt_id": "cluster-a",
        "marker_attempt_id": "marker-a",
        "cluster_id": "0",
        "review_id": "a" * 32,
    }
    receiver = {"provider": "p", "model": "m", "endpoint": "e" * 16}
    summary = "单簇资料：聚类簇：0"

    assert fingerprint(base, summary, receiver) == fingerprint(dict(base), summary, receiver)
    assert fingerprint(base, summary, receiver) != fingerprint(
        {**base, "run_id": "run-b"}, summary, receiver
    )
    assert fingerprint(base, summary, receiver) != fingerprint(
        {**base, "cluster_attempt_id": "cluster-b"}, summary, receiver
    )
    assert fingerprint(base, summary, receiver) != fingerprint(base, summary + "改", receiver)
    assert fingerprint(base, summary, receiver) != fingerprint(
        base, summary, {**receiver, "endpoint": "f" * 16}
    )


def test_endpoint_version_distinguishes_same_model_different_address():
    class _Client:
        def __init__(self, base_url):
            self.base_url = base_url

    a = endpoint_version(_Client("https://a.example/v1"), "custom", None)
    b = endpoint_version(_Client("https://b.example/v1"), "custom", None)

    assert a != b
    assert len(a) == 16 and "example" not in a and "http" not in a


def test_endpoint_label_keeps_only_host_and_port():
    class _Client:
        def __init__(self, base_url):
            self.base_url = base_url

    label = endpoint_label(
        _Client("https://user:secret@Host.Example:8443/v1/x?token=abc#frag"),
        "custom",
        None,
    )

    assert label == "host.example:8443"


def test_cluster_first_turn_skips_auto_title(annotated, monkeypatch):  # noqa: F811
    d = annotated
    d.client.app.state.agent.agent_runtime = _answer_runtime()
    preview = _preview(d).json()
    named: list[str] = []

    def fake_auto(agent):
        def hook(store, session_id):
            named.append(session_id)

        return hook

    monkeypatch.setattr("src.api.routes_chat._auto_name", fake_auto)

    plain, _ = _chat(d, session_id=d.sid, prompt="解释数据")
    assert plain.status_code == 200 and named == [d.sid]

    with_cluster, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )
    assert with_cluster.status_code == 200
    assert named == [d.sid]


def test_cluster_turn_freezes_runtime_against_hot_swap(annotated, monkeypatch):  # noqa: F811
    d = annotated

    class _Client:
        def __init__(self, base_url):
            self.base_url = base_url

    original = _Client("https://a.example/v1")
    runtime = _answer_runtime()
    runtime.llm_client = original
    runtime.model = "frozen-model"
    d.client.app.state.agent.agent_runtime = runtime
    preview = _preview(d).json()
    assert preview["recipient"]["endpoint_label"] == "a.example"

    captured: dict[str, Any] = {}

    def fake_run_turn(agent, store, session_id, prompt, emit, **kwargs):
        captured.update(kwargs)
        # 模拟验证通过后设置被保存、agent_runtime 被热切。
        runtime.llm_client = _Client("https://b.example/v1")
        runtime.model = "swapped-model"

    monkeypatch.setattr("src.api.routes_chat.run_turn", fake_run_turn)

    response, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )

    assert response.status_code == 200
    frozen = captured["runtime"]
    assert frozen is not runtime
    assert frozen.llm_client is original
    assert frozen.model == "frozen-model"


def _reject_marker_review(d):
    revision = d.client.get(d.marker_path).json()["revision"]
    return d.client.post(
        f"{d.marker_path}/{d.maid}/review",
        json={"decision": "rejected", "revision": revision, "reason": "改判"},
    )


def test_replay_after_source_invalidation_does_not_revalidate(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    body = {
        "session_id": d.sid,
        "prompt": "讨论这个簇",
        "discussion": True,
        "submission_id": "sub-invalidate",
        "cluster_context": _selection(preview),
    }
    first, events = _chat(d, **body)
    assert first.status_code == 200

    assert _reject_marker_review(d).status_code == 200
    second, replayed = _chat(d, **body)

    # 已成功提交的同身份重试只回放，不因源文件/复核变化重新校验。
    assert second.status_code == 200
    assert second.headers["x-turn-id"] == first.headers["x-turn-id"]
    assert replayed == events
    assert len(runtime.calls) == 1


def test_new_submission_after_source_invalidation_rejects(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    assert _reject_marker_review(d).status_code == 200
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime

    response, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        submission_id="sub-fresh",
        cluster_context=_selection(preview),
    )

    assert response.status_code == 409
    assert "拒绝" in response.json()["detail"]
    assert runtime.calls == []


def test_chat_rejects_changed_receiver_endpoint(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    selection = _selection(preview)
    selection["recipient"] = {**selection["recipient"], "endpoint": "0" * 16}
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime

    response, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=selection,
    )

    assert response.status_code == 409
    assert "接收方" in response.json()["detail"]
    assert runtime.calls == []


def test_preview_and_send_reject_archived_session(annotated):  # noqa: F811
    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    d.store.archive_session(d.sid, True)

    archived_preview = _preview(d)
    response, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )

    assert archived_preview.status_code == 409
    assert "归档" in archived_preview.json()["detail"]
    assert response.status_code == 409 and "归档" in response.json()["detail"]
    assert runtime.calls == []


def test_run_turn_uses_frozen_runtime_when_provided():
    from src.api.chat_service import run_turn
    from src.ui.session_store import SessionStore
    from tests.unit.fakes import FakeAgent

    agent = FakeAgent()
    frozen = FakeRuntime()
    store = SessionStore()
    sid = store.create_session()

    run_turn(agent, store, sid, "问题", lambda _: True, runtime=frozen)

    assert len(frozen.calls) == 1
    assert agent.agent_runtime.calls == []


def test_second_turn_history_uses_placeholder_not_private_answer(annotated):  # noqa: F811
    """带簇引用的答复仍原样存本地，但下一轮上游历史只见无内容占位。"""
    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime("TEST_CLUSTER_MARKER_17 3.42 复述")
    d.client.app.state.agent.agent_runtime = runtime

    _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )
    _chat(d, session_id=d.sid, prompt="继续", discussion=True)

    upstream = " ".join(
        str(message.get("content")) for message in runtime.calls[1]["context"]["history"]
    )
    assert "本轮回答引用了所选簇资料" in upstream
    assert "TEST_CLUSTER_MARKER_17" not in upstream

    stored = d.store.get_messages(d.sid)
    assert any(
        "TEST_CLUSTER_MARKER_17" in message["content"]
        for message in stored
        if message["role"] == "assistant"
    )


def test_failed_turn_partial_answer_keeps_local_binding(annotated):  # noqa: F811
    """异常前已发出的正文落库时同样带本地绑定，下一轮只能看到占位。"""
    d = annotated
    preview = _preview(d).json()

    class _ExplodingRuntime:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def execute(self, user_input, context=None, on_event=None, **kwargs):
            self.calls.append({"user_input": user_input, "context": context, **kwargs})
            on_event(
                {
                    "type": "delta",
                    "source": "answer",
                    "text": "TEST_CLUSTER_MARKER_17 3.42 复述",
                }
            )
            raise RuntimeError("模型流中断")

    runtime = _ExplodingRuntime()
    d.client.app.state.agent.agent_runtime = runtime

    response, events = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )

    assert response.status_code == 200
    assert events[-1]["type"] == "error"
    partial = d.store.get_messages(d.sid)[-1]
    assert "TEST_CLUSTER_MARKER_17" in partial["content"]
    assert partial["results"]["selected_cluster"]["version"] == preview["version"]

    _chat(d, session_id=d.sid, prompt="继续", discussion=True)
    upstream = " ".join(
        str(message.get("content")) for message in runtime.calls[1]["context"]["history"]
    )
    assert "本轮回答引用了所选簇资料" in upstream
    assert "TEST_CLUSTER_MARKER_17" not in upstream


def test_cluster_retrieval_pins_local_backend_against_hot_swap():
    """所选簇轮固定提交时本机库；远程接收方永远收不到本轮查询参数。"""
    from types import SimpleNamespace

    from src.control.agent_runtime import AgentRuntime

    class _Backend:
        def __init__(self, name: str) -> None:
            self.name = name
            self.requests: list[Any] = []

        def search(self, request, *, reranker=None):
            self.requests.append(request)
            return {"backend": self.name}

    class _Workflow:
        def __init__(self, backend) -> None:
            self.knowledge_backend = backend
            self.seen: list[dict[str, Any]] = []

        def search_knowledge_for_agent(
            self,
            query,
            context,
            *,
            backend=None,
            scope=None,
            max_evidence=None,
            cursor=None,
            sources_only=False,
            source_id=None,
            include_run_memory=True,
            all_projects=True,
        ):
            if backend is None:
                name = self.knowledge_backend.settings.backend
                target = self.knowledge_backend.backends[name]
            else:
                target = backend
            self.seen.append(
                {
                    "backend": target.name,
                    "query": query,
                    "scope": scope,
                    "source_id": source_id,
                    "cursor": cursor,
                }
            )
            return target.search(
                SimpleNamespace(
                    query=query,
                    scope=scope,
                    max_evidence=max_evidence,
                    cursor=cursor,
                    sources_only=sources_only,
                    source_id=source_id,
                    include_run_memory=include_run_memory,
                    all_projects=all_projects,
                )
            )

    local = _Backend("local")
    remote = _Backend("remote")
    settings = SimpleNamespace(
        backend="local", remote_url="https://remote.example", remote_token="tok"
    )
    selectable = SimpleNamespace(
        name="selectable", settings=settings, backends={"local": local, "remote": remote}
    )
    workflow = _Workflow(selectable)
    runtime = object.__new__(AgentRuntime)
    runtime.workflow_manager = workflow
    call = SimpleNamespace(
        function=SimpleNamespace(
            name="search_knowledge",
            arguments=json.dumps(
                {
                    "query": "cluster 0 markers",
                    "scope": "project",
                    "source_id": "lib-1",
                    "cursor": "c1",
                }
            ),
        )
    )

    runtime._dispatch(call, "cluster 0 markers", {}, discussion=True, knowledge_backend=local)
    settings.backend = "remote"  # 校验后设置热切，不改变本轮固定后端。
    runtime._dispatch(call, "cluster 0 markers", {}, discussion=True, knowledge_backend=local)

    assert [item["backend"] for item in workflow.seen] == ["local", "local"]
    assert workflow.seen[0]["scope"] == "project"
    assert workflow.seen[0]["source_id"] == "lib-1"
    assert workflow.seen[0]["cursor"] == "c1"
    assert remote.requests == []
    assert len(local.requests) == 2

    # 普通方法讨论仍按当前全局设置，不受所选簇固定逻辑影响。
    runtime._dispatch(call, "公开问题", {}, discussion=True)
    assert workflow.seen[-1]["backend"] == "remote"


def test_cluster_turn_wires_local_backend_or_reports_unavailable(annotated):  # noqa: F811
    from types import SimpleNamespace

    d = annotated
    preview = _preview(d).json()
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    local = SimpleNamespace(name="local")
    d.client.app.state.knowledge_backend = SimpleNamespace(
        settings=SimpleNamespace(backend="local"), backends={"local": local}
    )

    first, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )
    assert first.status_code == 200
    assert runtime.calls[0]["knowledge_backend"] is local
    assert runtime.calls[0]["knowledge_unavailable"] is None

    d.client.app.state.knowledge_backend = SimpleNamespace(
        settings=SimpleNamespace(backend="remote"), backends={"local": local}
    )
    second, _ = _chat(
        d,
        session_id=d.sid,
        prompt="再讨论一次",
        discussion=True,
        cluster_context=_selection(preview),
    )
    assert second.status_code == 200
    assert runtime.calls[1]["knowledge_backend"] is None
    assert "本机资料库" in runtime.calls[1]["knowledge_unavailable"]


def test_validation_and_registration_share_session_lock(annotated, monkeypatch):  # noqa: F811
    """源版本/复核校验与回合注册在同一会话锁内，注册后不再可被并发新提交插入。"""
    from src.api import routes_chat, session_locks
    from src.api.turn_registry import turn_registry

    d = annotated
    d.client.app.state.agent.agent_runtime = _answer_runtime()
    preview = _preview(d).json()
    observed: dict[str, bool] = {}
    real_resolve = routes_chat._resolve_cluster
    real_create = turn_registry.create

    def probing_resolve(*args, **kwargs):
        observed["validate"] = session_locks.lock_for(d.sid).locked()
        return real_resolve(*args, **kwargs)

    def probing_create(session_id, submission_id, request_key):
        observed["create"] = session_locks.lock_for(session_id).locked()
        return real_create(session_id, submission_id, request_key)

    monkeypatch.setattr(routes_chat, "_resolve_cluster", probing_resolve)
    monkeypatch.setattr(turn_registry, "create", probing_create)

    response, _ = _chat(
        d,
        session_id=d.sid,
        prompt="讨论这个簇",
        discussion=True,
        cluster_context=_selection(preview),
    )

    assert response.status_code == 200, response.text
    assert observed == {"validate": True, "create": True}


def test_marker_review_write_joins_session_lock(annotated):  # noqa: F811
    """marker 复核写入与聊天校验+注册共用会话锁，不能在校验窗口内改判。"""
    d = annotated
    from src.api import session_locks

    revision = d.client.get(d.marker_path).json()["revision"]
    lock = session_locks.lock_for(d.sid)
    assert lock.acquire(blocking=False)
    try:
        blocked = d.client.post(
            f"{d.marker_path}/{d.maid}/review",
            json={"decision": "rejected", "revision": revision, "reason": "并发改判"},
        )
    finally:
        lock.release()

    assert blocked.status_code == 409
    assert "进行" in blocked.json()["detail"]


def test_research_context_submission_replays_after_background_change(annotated):  # noqa: F811
    """带研究背景的同一提交在背景版本变化后仍原样回放；新提交必须重验。"""
    d = annotated
    background = d.store.save_project_background(
        d.pid, {"species": "人", "tissue": "肝", "research_question": "比较两组"}
    )
    runtime = _answer_runtime()
    d.client.app.state.agent.agent_runtime = runtime
    body = {
        "session_id": d.sid,
        "prompt": "解释数据",
        "submission_id": "sub-background",
        "research_context": {
            "project_id": d.pid,
            "version": background["version"],
            "fields": ["species"],
        },
    }

    first, events = _chat(d, **body)
    d.store.save_project_background(
        d.pid, {"species": "小鼠", "tissue": "肝", "research_question": "换一组"}
    )
    replay, replayed = _chat(d, **body)

    assert first.status_code == 200 and replay.status_code == 200
    assert replay.headers["x-turn-id"] == first.headers["x-turn-id"]
    assert replayed == events
    assert len(runtime.calls) == 1

    changed, _ = _chat(d, **(body | {"prompt": "换个问题"}))
    assert changed.status_code == 409
    assert "不一致" in changed.json()["detail"]

    fresh, _ = _chat(
        d,
        session_id=d.sid,
        prompt="新问题",
        submission_id="sub-fresh-background",
        research_context={
            "project_id": d.pid,
            "version": background["version"],
            "fields": ["species"],
        },
    )
    assert fresh.status_code == 409
    assert "版本" in fresh.json()["detail"]
    assert len(runtime.calls) == 1
