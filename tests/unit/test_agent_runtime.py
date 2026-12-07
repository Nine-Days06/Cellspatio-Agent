"""AgentRuntime: tool-calling dispatch, HITL short-circuit, no-tool direct, legacy fallback."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def _knowledge_tool_default_off(monkeypatch):
    """既有用例基于旧工具链；显式回退，避免开发环境 .env 干扰。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "legacy")


def _tool_call_response(name: str, arguments: dict) -> SimpleNamespace:
    tc = SimpleNamespace(
        id=f"call_{name}",
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments, ensure_ascii=False)),
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=[tc]))]
    )


def _text_response(content: str, finish_reason: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content, tool_calls=None),
                finish_reason=finish_reason,
            )
        ]
    )


def _claims_block(*evidence_ids: str, text: str = "有本轮证据支撑的论断") -> str:
    claims = [{"text": text, "evidence_ids": list(evidence_ids)}]
    return f"\n```claims\n{json.dumps(claims, ensure_ascii=False)}\n```"


class FakeLLM:
    """Returns pre-set responses in queue, records each create kwargs."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("FakeLLM response queue exhausted")
        return self._responses.pop(0)


class FakeWM:
    """WorkflowManager surface: records tool landings, returns pre-set results."""

    def __init__(self, results: dict):
        self.results = results
        self.calls: list[tuple[str, dict]] = []
        self.fallback_calls: list[str] = []
        self.knowledge_backend = SimpleNamespace(settings=SimpleNamespace(backend="local"))

    def run_analysis_for_agent(self, analysis_type, params, context):
        self.calls.append(("run_analysis", {"analysis_type": analysis_type, "params": params}))
        return self.results["run_analysis"]

    def search_datasets_for_agent(self, query, params, context):
        self.calls.append(("search_datasets", {"query": query, "params": params}))
        return self.results["search_datasets"]

    def query_knowledge_for_agent(self, query, context):
        self.calls.append(("query_knowledge", {"query": query}))
        return self.results["query_knowledge"]

    def search_knowledge_for_agent(
        self,
        query,
        context,
        *,
        scope=None,
        max_evidence=None,
        cursor=None,
        sources_only=False,
        source_id=None,
        include_run_memory=False,
        all_projects=False,
        backend=None,
    ):
        recorded = {
            "query": query,
            "scope": scope,
            "max_evidence": max_evidence,
            "cursor": cursor,
            "sources_only": sources_only,
            "source_id": source_id,
        }
        if backend is not None:
            recorded["backend"] = backend
        self.calls.append(("search_knowledge", recorded))
        result = self.results["search_knowledge"]
        return result.pop(0) if isinstance(result, list) else result

    def query_memory_for_agent(self, query, context):
        self.calls.append(("query_memory", {"query": query}))
        return self.results["query_memory"]

    def execute_workflow(self, user_input, context=None):
        self.fallback_calls.append(user_input)
        return self.results.get(
            "fallback", {"status": "success", "type": "general_response", "message": "fallback"}
        )


def _make_runtime(llm, wm=None):
    from src.control.agent_runtime import AgentRuntime

    wm = wm or FakeWM({})
    return AgentRuntime(llm_client=llm, model="fake-model", workflow_manager=wm), wm


def test_dispatches_run_analysis_and_continues_to_final_answer():
    """非单细胞分析结果回灌模型，本轮以模型的合并回答收口。"""
    llm = FakeLLM(
        [
            _tool_call_response(
                "run_analysis", {"analysis_type": "differential_expression", "question": "做差异"}
            ),
            _text_response("差异表达完成，共 10 个显著基因。"),
        ]
    )
    wm = FakeWM(
        {
            "run_analysis": {
                "status": "success",
                "analysis_type": "differential_expression",
                "message": "ok",
                "results": {},
                "continue_tool_loop": True,
            }
        }
    )
    runtime, wm = _make_runtime(llm, wm)

    result = runtime.execute(
        "对这份数据做差异表达分析", context={"downloaded_assets": [{"access_path": "a.csv"}]}
    )

    assert result["status"] == "success"
    assert result["message"] == "差异表达完成，共 10 个显著基因。"
    assert wm.calls[0][0] == "run_analysis"
    assert wm.calls[0][1]["analysis_type"] == "differential_expression"
    sent = llm.calls[0]["messages"]
    assert sent[-1]["role"] == "user"
    assert "tools" in llm.calls[0]
    assert len(llm.calls) == 2


def test_hitl_needs_confirmation_short_circuits_without_second_llm_call():
    llm = FakeLLM([_tool_call_response("search_datasets", {"query": "GSE123456"})])
    wm = FakeWM(
        {
            "search_datasets": {
                "status": "needs_confirmation",
                "type": "fetch_data",
                "candidates": [],
                "message": "选一个",
            }
        }
    )
    runtime, wm = _make_runtime(llm, wm)

    result = runtime.execute("帮我下载 GSE123456")

    assert result["status"] == "needs_confirmation"
    assert len(llm.calls) == 1  # No second summary round


def test_no_tool_call_returns_general_message():
    llm = FakeLLM([_text_response("你好，有什么可以帮你？")])
    runtime, wm = _make_runtime(llm)

    result = runtime.execute("你好")

    assert result["status"] == "success"
    assert result["type"] == "general_response"
    assert "你好" in result["message"]
    assert wm.calls == []


def test_history_from_context_is_sent_to_llm():
    llm = FakeLLM([_text_response("ok")])
    runtime, _ = _make_runtime(llm)
    history = [
        {"role": "user", "content": "上一问"},
        {"role": "assistant", "content": "上一答"},
    ]

    runtime.execute("继续", context={"history": history})

    assert "上一问" in [m["content"] for m in llm.calls[0]["messages"] if m.get("role") == "user"]


def test_no_llm_falls_back_to_workflow_manager():
    runtime, wm = _make_runtime(None)
    result = runtime.execute("做差异表达")
    assert wm.fallback_calls == ["做差异表达"]
    assert result["message"] == "fallback"


def test_llm_exception_falls_back_to_workflow_manager():
    class BoomLLM:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    raise RuntimeError("api down")

    runtime, wm = _make_runtime(BoomLLM())
    result = runtime.execute("做差异表达")
    assert wm.fallback_calls == ["做差异表达"]
    assert result["status"] == "success"


def test_exception_after_dispatch_does_not_rerun_workflow():
    """工具已执行后 LLM 再失败，不得回退旧工作流重复副作用。"""

    class FailsAfterFirst(FakeLLM):
        def _create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                return _tool_call_response(
                    "run_analysis",
                    {"analysis_type": "differential_expression", "question": "做差异"},
                )
            raise RuntimeError("api down")

    wm = FakeWM(
        {
            "run_analysis": {
                "status": "partial_failure",
                "type": "analysis",
                "message": "需要输入",
                "results": {"output_file": "a.csv"},
            }
        }
    )
    runtime, wm = _make_runtime(FailsAfterFirst([]), wm)

    result = runtime.execute("做差异表达")

    assert wm.calls and not wm.fallback_calls
    assert result["status"] == "error"
    assert result["results"] == {"output_file": "a.csv"}
    assert "请勿直接重复执行" in result["message"]


def test_query_knowledge_dispatch():
    llm = FakeLLM([_tool_call_response("query_knowledge", {"query": "TP53 在癌症中的作用"})])
    wm = FakeWM(
        {
            "query_knowledge": {
                "status": "success",
                "type": "knowledge_response",
                "response": "抑癌",
                "references": [],
            }
        }
    )
    runtime, wm = _make_runtime(llm, wm)

    result = runtime.execute("TP53 在癌症中的作用是什么？")

    assert wm.calls == [("query_knowledge", {"query": "TP53 在癌症中的作用"})]
    assert result["type"] == "knowledge_response"


def test_query_memory_dispatch():
    """query_memory 分发到 workflow_manager 后继续本轮，由模型收口回答。"""
    llm = FakeLLM(
        [
            _tool_call_response("query_memory", {"query": "上次差异表达用的什么参数"}),
            _text_response("上次用的是 DESeq2，FDR 0.05。"),
        ]
    )
    wm = FakeWM(
        {
            "query_memory": {
                "status": "success",
                "type": "memory_response",
                "response": "run-abc123 使用 DESeq2，FDR=0.05",
                "continue_tool_loop": True,
            }
        }
    )
    runtime, wm = _make_runtime(llm, wm)

    result = runtime.execute("上次那个差异表达分析用的什么参数？")

    assert wm.calls == [("query_memory", {"query": "上次差异表达用的什么参数"})]
    assert result["status"] == "success"
    assert result["message"] == "上次用的是 DESeq2，FDR 0.05。"


def test_search_knowledge_hidden_and_rejected_when_flag_off(monkeypatch):
    """legacy 回退：工具清单不暴露，模型硬调用也只得到未知工具错误。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "legacy")
    from src.control.tools import build_tool_schemas

    assert "search_knowledge" not in {schema["function"]["name"] for schema in build_tool_schemas()}
    llm = FakeLLM([_tool_call_response("search_knowledge", {"query": "TP53"})])
    runtime, wm = _make_runtime(llm)

    result = runtime.execute("TP53 的证据")

    assert wm.calls == []
    assert result["status"] == "error"
    assert "未知工具" in result["message"]


def test_search_knowledge_dispatches_and_continues_round(monkeypatch):
    """开启后：schema 暴露、证据结果非终态，模型据此继续回答。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("基于 [E1] 的回答"),
        ]
    )
    wm = FakeWM(
        {
            "search_knowledge": {
                "status": "success",
                "type": "knowledge_evidence",
                "evidence": [{"evidence_id": "E1", "content": "x"}],
                "sources": [],
                "evidence_count": 1,
                "continue_tool_loop": True,
            }
        }
    )
    runtime, wm = _make_runtime(llm, wm)

    result = runtime.execute("TP53 的证据")

    assert wm.calls == [
        (
            "search_knowledge",
            {
                "query": "TP53",
                "scope": None,
                "max_evidence": None,
                "cursor": None,
                "sources_only": False,
                "source_id": None,
            },
        )
    ]
    assert "search_knowledge" in {schema["function"]["name"] for schema in llm.calls[0]["tools"]}
    assert "[E#]" in llm.calls[0]["messages"][0]["content"]
    assert result["message"] == "基于 [E1] 的回答"
    assert result["outcome"] == "supported_answer"
    package = result["results"]["knowledge_evidence"]
    assert package["citations"] == ["E1"]
    assert package["evidence"][0]["content"] == "x"
    assert package["claims"] == []


def test_search_knowledge_forwards_answer_scope_and_limit(monkeypatch):
    """检索参数由 schema 原样进入工作流入口，不被运行时丢弃。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response(
                "search_knowledge",
                {"query": "TP53", "scope": "answer", "max_evidence": 12},
            ),
            _text_response("答 [E1]"),
        ]
    )
    runtime, wm = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    runtime.execute("TP53 的机制")

    assert wm.calls[0][1] == {
        "query": "TP53",
        "scope": "answer",
        "max_evidence": 12,
        "cursor": None,
        "sources_only": False,
        "source_id": None,
    }


def test_search_knowledge_forwards_exhaustive_paging_fields(monkeypatch):
    """分页游标、来源清单开关与指定来源都由 schema 原样进入工作流。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response(
                "search_knowledge",
                {
                    "query": "盘点",
                    "scope": "exhaustive",
                    "cursor": "abc",
                    "sources_only": True,
                    "source_id": "PMID 123",
                },
            ),
            _text_response("答 [E1]"),
        ]
    )
    runtime, wm = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    runtime.execute("盘点文献")

    assert wm.calls[0][1] == {
        "query": "盘点",
        "scope": "exhaustive",
        "max_evidence": None,
        "cursor": "abc",
        "sources_only": True,
        "source_id": "PMID 123",
    }


def test_sources_only_page_survives_finalize_with_paging_metadata(monkeypatch):
    """sources_only 的“0 证据 + N 来源”不能被收口成证据不足，元数据要落到证据包。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response(
                "search_knowledge",
                {"query": "盘点", "scope": "exhaustive", "sources_only": True},
            ),
            _text_response(
                '已列出文献来源。\n```claims\n[{"text": "无证据的论断", "evidence_ids": ["E1"]}]\n```'
            ),
        ]
    )
    wm = FakeWM(
        {
            "search_knowledge": {
                "status": "success",
                "type": "knowledge_evidence",
                "query": "盘点",
                "scope": "exhaustive",
                "evidence": [],
                "sources": [{"source_id": "PMID 1", "title": "A paper", "evidence_ids": []}],
                "evidence_count": 0,
                "source_count": 1,
                "has_more": True,
                "next_cursor": "cursor-1",
                "coverage_message": "这是有界一页，不代表已找全。",
                "rerank_status": "applied",
                "continue_tool_loop": True,
            }
        }
    )
    runtime, _ = _make_runtime(llm, wm)

    result = runtime.execute("盘点文献")

    package = result["results"]["knowledge_evidence"]
    assert result["status"] == "success"
    assert result["message"] == "已列出文献来源。"
    assert result["outcome"] == "sources_only"
    assert package["evidence"] == []
    assert package["outcome"] == "sources_only"
    assert package["claims"] == []
    assert package["evidence_count"] == 0
    assert package["sources"] == [{"source_id": "PMID 1", "title": "A paper", "evidence_ids": []}]
    assert package["source_count"] == 1
    assert package["scope"] == "exhaustive"
    assert package["has_more"] is True
    assert package["next_cursor"] == "cursor-1"
    assert "不代表已找全" in package["coverage_message"]
    assert package["rerank_status"] == "applied"


def test_explicit_claims_block_is_stored_and_stripped(monkeypatch):
    """模型显式给出的 claims 才落包；围栏块不进入用户可见正文。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    claims_block = '\n```claims\n[{"text": "TP53 是抑癌基因", "evidence_ids": ["E1"]}]\n```'
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("TP53 是抑癌基因 [E1]" + claims_block),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("TP53")

    assert result["message"] == "TP53 是抑癌基因 [E1]"
    assert result["results"]["knowledge_evidence"]["claims"] == [
        {"text": "TP53 是抑癌基因", "evidence_ids": ["E1"]}
    ]


def test_plain_chat_keeps_legacy_claims_coercion(monkeypatch):
    """严格字段形状只作用于带证据的方法讨论，普通对话沿用宽松文本转换。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response(
                'TP53 是抑癌基因 [E1]\n```claims\n[{"text": 123, "evidence_ids": ["E1"]}]\n```'
            ),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("TP53")

    assert result["outcome"] == "supported_answer"
    assert result["message"] == "TP53 是抑癌基因 [E1]"
    assert result["results"]["knowledge_evidence"]["claims"] == [
        {"text": "123", "evidence_ids": ["E1"]}
    ]


def test_plain_chat_keeps_legacy_claim_id_mapping_coercion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """普通对话仍按旧行为迭代 ID 映射的键。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response(
                "TP53 是抑癌基因 [E1]\n```claims\n"
                '[{"text": "TP53 是抑癌基因", "evidence_ids": {"E1": true}}]\n```'
            ),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("TP53")

    assert result["outcome"] == "supported_answer"
    assert result["results"]["knowledge_evidence"]["claims"] == [
        {"text": "TP53 是抑癌基因", "evidence_ids": ["E1"]}
    ]


def test_evidence_ids_continue_across_multiple_tool_calls(monkeypatch):
    """同一轮两次检索的 E 编号接续（E1 → E2），不跨调用重号。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    evidences = [
        {
            "status": "success",
            "type": "knowledge_evidence",
            "evidence": [{"evidence_id": "E1", "chunk_id": "c1", "content": "x"}],
            "sources": [{"source_id": "s1", "evidence_ids": ["E1"]}],
            "evidence_count": 1,
            "continue_tool_loop": True,
        },
        {
            "status": "success",
            "type": "knowledge_evidence",
            "evidence": [{"evidence_id": "E1", "chunk_id": "c2", "content": "y"}],
            "sources": [{"source_id": "s2", "evidence_ids": ["E1"]}],
            "evidence_count": 1,
            "continue_tool_loop": True,
        },
    ]
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "q1"}),
            _tool_call_response("search_knowledge", {"query": "q2"}),
            _text_response("见 [E1] [E2]"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": evidences}))

    runtime.execute("两个检索")

    tool_messages = [m for m in llm.calls[2]["messages"] if m.get("role") == "tool"]
    first = json.loads(tool_messages[0]["content"])
    second = json.loads(tool_messages[1]["content"])
    assert first["evidence"][0]["evidence_id"] == "E1"
    assert second["evidence"][0]["evidence_id"] == "E2"
    assert second["sources"][0]["evidence_ids"] == ["E2"]


def test_duplicate_chunk_across_tool_calls_is_dropped(monkeypatch):
    """同一 chunk 被两次检索命中时只保留首条证据，第二次不再分配 E 编号。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    evidence = {
        "status": "success",
        "type": "knowledge_evidence",
        "evidence": [{"evidence_id": "E1", "chunk_id": "same", "content": "x"}],
        "sources": [{"source_id": "s1", "evidence_ids": ["E1"]}],
        "evidence_count": 1,
        "continue_tool_loop": True,
    }
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "q1"}),
            _tool_call_response("search_knowledge", {"query": "q2"}),
            _text_response("见 [E1]"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": [evidence, dict(evidence)]}))

    runtime.execute("同一 chunk 两次")

    tool_messages = [m for m in llm.calls[2]["messages"] if m.get("role") == "tool"]
    first = json.loads(tool_messages[0]["content"])
    second = json.loads(tool_messages[1]["content"])
    assert [item["evidence_id"] for item in first["evidence"]] == ["E1"]
    assert second["evidence"] == []
    assert second["sources"] == []
    assert second["evidence_count"] == 0
    assert "未新增证据" in second["message"]


def test_default_on_exposes_literature_tool_without_legacy_flag(monkeypatch):
    """未配置开关时运行时默认暴露检索工具，不再暴露旧 query_knowledge。"""
    monkeypatch.delenv("AGENT_KNOWLEDGE_TOOL", raising=False)
    llm = FakeLLM([_text_response("你好")])
    runtime, _ = _make_runtime(llm)

    runtime.execute("你好")

    names = [tool["function"]["name"] for tool in llm.calls[0]["tools"]]
    assert "search_knowledge" in names
    assert "query_knowledge" not in names
    assert "search_knowledge" in llm.calls[0]["messages"][0]["content"]


def test_route_hint_points_to_exposed_knowledge_tool(monkeypatch):
    """默认链路的路由提示不能建议一个已隐藏的旧工具。"""
    monkeypatch.delenv("AGENT_KNOWLEDGE_TOOL", raising=False)
    llm = FakeLLM([_text_response("TP53 是抑癌基因")])
    runtime, _ = _make_runtime(llm)
    runtime.router = SimpleNamespace(
        hint=lambda _text: {
            "modality": "knowledge",
            "skill": "query_knowledge",
            "best_practices": None,
        }
    )

    runtime.execute("TP53 是什么")

    system = llm.calls[0]["messages"][0]["content"]
    assert "建议技能: search_knowledge" in system
    assert "建议技能: query_knowledge" not in system


def test_deprecated_query_knowledge_is_rejected_when_not_legacy(monkeypatch):
    """默认开启检索后，模型幻觉调用旧成品回答工具也不得执行。"""
    monkeypatch.delenv("AGENT_KNOWLEDGE_TOOL", raising=False)
    llm = FakeLLM(
        [
            _tool_call_response("query_knowledge", {"query": "TP53"}),
            _text_response("TP53 是抑癌基因"),
        ]
    )
    runtime, wm = _make_runtime(llm)

    result = runtime.execute("TP53")

    assert wm.calls == []
    assert result["status"] == "success"
    assert "抑癌基因" in result["message"]


def test_default_mode_without_llm_does_not_route_knowledge_to_old_workflow(monkeypatch):
    """默认开启检索时，无 LLM 降级也不能把知识问题送进旧成品回答工作流。"""
    from src.control.agent_runtime import AgentRuntime

    monkeypatch.delenv("AGENT_KNOWLEDGE_TOOL", raising=False)
    wm = FakeWM({})
    runtime = AgentRuntime(llm_client=None, model="none", workflow_manager=wm)

    result = runtime.execute("TP53 在癌症中的作用是什么？")

    assert result["status"] == "error"
    assert "对话模型暂时不可用" in result["message"]
    assert wm.fallback_calls == []


def test_default_mode_blocks_old_answer_returned_by_fallback(monkeypatch):
    """分类器漏判时，旧工作流返回的成品回答也不能进入默认链路。"""
    from src.control.agent_runtime import AgentRuntime

    monkeypatch.delenv("AGENT_KNOWLEDGE_TOOL", raising=False)
    wm = FakeWM(
        {
            "fallback": {
                "status": "success",
                "type": "knowledge_response",
                "response": "旧成品回答",
            }
        }
    )
    runtime = AgentRuntime(llm_client=None, model="none", workflow_manager=wm)

    result = runtime.execute("什么是批次效应")

    assert result["status"] == "error"
    assert "对话模型暂时不可用" in result["message"]


def _evidence_result(
    *, evidence_id: str = "E1", chunk_id: str = "c1", content: str = "TP53 证据"
) -> dict:
    """构造带一条可引用证据的检索工具结果。"""
    return {
        "status": "success",
        "type": "knowledge_evidence",
        "query": "TP53",
        "evidence": [
            {
                "evidence_id": evidence_id,
                "chunk_id": chunk_id,
                "title": "A paper",
                "content": content,
                "file_path": "D:/private/paper.pdf",
            }
        ],
        "sources": [{"source_id": "s1", "evidence_ids": [evidence_id]}],
        "evidence_count": 1,
        "continue_tool_loop": True,
    }


def test_invalid_citation_is_retried_once_then_accepted(monkeypatch):
    """首次回答引用不存在的编号，重写一次后通过校验。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("见 [E9]"),
            _text_response("重写后见 [E1]"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("TP53")

    assert len(llm.calls) == 3
    assert "tools" not in llm.calls[2]
    assert "[E1]" in llm.calls[2]["messages"][-1]["content"]
    assert "[E#]" not in llm.calls[2]["messages"][-1]["content"]
    assert result["status"] == "success"
    assert result["message"] == "重写后见 [E1]"
    assert result["outcome"] == "supported_answer"


@pytest.mark.parametrize(
    ("first_content", "second_content", "payload_ids", "expected_id"),
    [
        ("短证据", "x" * 5000, [["E1"], []], "E1"),
        ("x" * 5000, "短证据", [[], ["E2"]], "E2"),
    ],
)
def test_citation_retry_uses_only_evidence_present_in_tool_payload(
    monkeypatch: pytest.MonkeyPatch,
    first_content: str,
    second_content: str,
    payload_ids: list[list[str]],
    expected_id: str,
) -> None:
    """只从实际回灌 JSON 取例，无论 trace 保留哪个编号。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    monkeypatch.setenv("AGENT_TOOL_RESULT_MAX_CHARS", "1000")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "q1"}),
            _tool_call_response("search_knowledge", {"query": "q2"}),
            _text_response("没有引用"),
            _text_response(f"重写后见 [{expected_id}]" + _claims_block(expected_id)),
        ]
    )
    results = [
        _evidence_result(content=first_content),
        _evidence_result(evidence_id="E2", chunk_id="c2", content=second_content),
    ]
    runtime, wm = _make_runtime(llm, FakeWM({"search_knowledge": results}))

    result = runtime.execute("讨论方法", discussion=True)

    assert [call[0] for call in wm.calls] == ["search_knowledge", "search_knowledge"]
    assert [item["function"]["name"] for item in llm.calls[0]["tools"]] == ["search_knowledge"]
    note = llm.calls[3]["messages"][-1]["content"]
    tool_messages = [
        message for message in llm.calls[3]["messages"] if message.get("role") == "tool"
    ]
    payload_evidence_ids = [
        [item["evidence_id"] for item in json.loads(message["content"]).get("evidence") or []]
        for message in tool_messages
    ]
    assert payload_evidence_ids == payload_ids
    assert result["results"]["knowledge_evidence"]["evidence_count"] == 2
    assert f"[{expected_id}]" in note
    other_id = "E2" if expected_id == "E1" else "E1"
    assert f"[{other_id}]" not in note
    assert "[E#]" not in note
    assert result["outcome"] == "supported_answer"
    assert result["message"] == f"重写后见 [{expected_id}]"


def test_citation_retry_omits_example_when_budget_removed_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """工具预算删掉全部证据时，不得虚构编号或保留字面占位符示例。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    monkeypatch.setenv("AGENT_TOOL_RESULT_MAX_CHARS", "1")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("没有引用"),
            _text_response("仍然没有引用"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("TP53")

    note = llm.calls[2]["messages"][-1]["content"]
    assert "[E" not in note
    assert result["outcome"] == "citation_invalid"


def test_invalid_citation_after_retry_reports_and_keeps_evidence(monkeypatch):
    """两次引用校验都失败时明确报错，并把已检索证据带回结果。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("没有引用"),
            _text_response("仍然没有引用"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("TP53")

    assert result["status"] == "error"
    assert result["outcome"] == "citation_invalid"
    assert "未通过引用校验" in result["message"]
    assert "[E1]" not in result["message"]
    assert "证据面板" in result["message"]
    package = result["results"]["knowledge_evidence"]
    assert package["outcome"] == "citation_invalid"
    assert package["evidence"][0]["evidence_id"] == "E1"
    assert package["citations"] == []
    assert "file_path" not in package["evidence"][0]
    assert "chunk_id" not in package["evidence"][0]
    assert package["claims"] == []


def test_citation_retry_with_out_of_range_id_stays_invalid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重写使用不存在的编号时仍返回 citation_invalid。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("没有引用"),
            _text_response("错误引用 [E9]"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("TP53")

    assert "[E1]" in llm.calls[2]["messages"][-1]["content"]
    assert "[E#]" not in llm.calls[2]["messages"][-1]["content"]
    assert result["outcome"] == "citation_invalid"
    assert "未通过引用校验" in result["message"]


def test_discussion_final_answer_with_length_reports_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同一条合法引用正文只因 finish_reason=length 就不能进入 supported_answer。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("结论尚未写完 [E1],", finish_reason="length"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["status"] == "error"
    assert result["outcome"] == "answer_incomplete"
    assert "未完成" in result["message"] and "重试" in result["message"]
    package = result["results"]["knowledge_evidence"]
    assert package["outcome"] == "answer_incomplete"
    assert package["evidence"][0]["evidence_id"] == "E1"
    assert package["citations"] == []
    assert package["claims"] == []
    assert "file_path" not in package["evidence"][0]


def test_discussion_citation_retry_with_length_reports_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """初答引用无效、重写虽含有效编号但明确截断时仍报告正文未完成。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("没有引用"),
            _text_response("重写尚未写完 [E1],", finish_reason="length"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "answer_incomplete"
    assert result["results"]["knowledge_evidence"]["citations"] == []
    assert result["results"]["knowledge_evidence"]["evidence_count"] == 1


def test_discussion_valid_citations_without_support_claims_are_insufficient(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """无关召回即使正文编号合法，也不能绕过本轮论断支撑声明。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "冷门方法"}),
            _text_response("这些片段不支持所问结论 [E1]。"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["status"] == "success"
    assert result["outcome"] == "insufficient_evidence"
    assert "没有足以支撑回答的论断" in result["message"]
    package = result["results"]["knowledge_evidence"]
    assert package["evidence_count"] == 1
    assert package["source_count"] == 1
    assert package["citations"] == []
    assert package["claims"] == []
    assert "claims" not in result["message"]
    assert len(llm.calls) == 2


@pytest.mark.parametrize("body", ["这些片段与问题无关 [E1]。", "这些片段与问题无关。"])
def test_discussion_explicit_empty_claims_is_insufficient_without_rewrite(
    monkeypatch: pytest.MonkeyPatch,
    body: str,
) -> None:
    """显式 [] 主动表示无可用证据，不再发起引用重写。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "冷门方法"}),
            _text_response(body + "\n```claims\n[]\n```"),
        ]
    )
    search_result = {
        **_evidence_result(),
        "has_more": True,
        "next_cursor": "cursor-1",
        "coverage_message": "有界结果",
    }
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": search_result}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["status"] == "success"
    assert result["outcome"] == "insufficient_evidence"
    assert len(llm.calls) == 2
    package = result["results"]["knowledge_evidence"]
    assert package["evidence_count"] == 1
    assert package["source_count"] == 1
    assert package["citations"] == []
    assert package["claims"] == []
    assert package["has_more"] is True
    assert package["next_cursor"] == "cursor-1"
    assert package["coverage_message"] == "有界结果"
    assert "```claims" not in result["message"]


def test_discussion_support_claim_requires_delivery_and_body_citation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """一个论断同时引用 E1/E2 时，正文只引 E1 就只能把 E1 记作支撑。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    search_result = {
        "status": "success",
        "type": "knowledge_evidence",
        "evidence": [
            {"evidence_id": "E1", "content": "证据一"},
            {"evidence_id": "E2", "content": "证据二"},
        ],
        "sources": [{"source_id": "s1", "evidence_ids": ["E1", "E2"]}],
        "evidence_count": 2,
        "continue_tool_loop": True,
    }
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response(
                "支持结论 [E1]"
                + '\n```claims\n[{"text": "结论", "evidence_ids": ["E1", "E2"]}]\n```'
            ),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": search_result}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "supported_answer"
    assert result["message"] == "支持结论 [E1]"
    package = result["results"]["knowledge_evidence"]
    assert package["citations"] == ["E1"]
    assert package["claims"] == [{"text": "结论", "evidence_ids": ["E1"]}]


@pytest.mark.parametrize(
    "claims_block",
    [
        '\n```claims\n{"text": "结论", "evidence_ids": ["E1"]}\n```',
        '\n```claims\n[{"text": "结论", "evidence_ids": "E1"}]\n```',
        '\n```claims\n[{"text": "", "evidence_ids": ["E1"]}]\n```',
        '\n```claims\n[{"text": "结论", "evidence_ids": []}]\n```',
        '\n```claims\n[{"text": "结论", "evidence_ids": ["E1"]}]\n```\n```claims\n[]\n```',
    ],
)
def test_discussion_malformed_or_multiple_claims_are_insufficient(
    monkeypatch: pytest.MonkeyPatch,
    claims_block: str,
) -> None:
    """损坏、错误字段类型或多个 claims 围栏都不能被当作可用支撑。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response("未支撑结论 [E1]" + claims_block),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["status"] == "success"
    assert result["outcome"] == "insufficient_evidence"
    assert "```claims" not in result["message"]
    assert result["results"]["knowledge_evidence"]["claims"] == []
    assert result["results"]["knowledge_evidence"]["citations"] == []


def test_discussion_unclosed_claims_cannot_support_or_leak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """坏围栏不缩短引用重写，第二块中的编号也不能成为正文引用。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    search_result = {
        "status": "success",
        "type": "knowledge_evidence",
        "evidence": [
            {"evidence_id": "E1", "content": "证据一"},
            {"evidence_id": "E2", "content": "证据二"},
        ],
        "sources": [{"source_id": "s1", "evidence_ids": ["E1", "E2"]}],
        "evidence_count": 2,
        "continue_tool_loop": True,
    }
    content = (
        "正文没有可见编号\n"
        '```claims\n[{"text": "合法块", "evidence_ids": ["E2"]}]\n```\n'
        '```claims\n[{"text": "损坏块", "evidence_ids": ["E1"]}]'
    )
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response(content),
            _text_response(
                '重写仍无可见编号\n```claims\n[{"text": "损坏块", "evidence_ids": ["E1"]}]'
            ),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": search_result}))

    result = runtime.execute("讨论方法", discussion=True)

    assert len(llm.calls) == 3
    assert result["outcome"] == "citation_invalid"
    assert "```claims" not in result["message"]
    assert "[E1]" not in result["message"]
    assert result["results"]["knowledge_evidence"]["claims"] == []
    assert result["results"]["knowledge_evidence"]["citations"] == []


def test_discussion_bad_citations_with_invalid_claims_retry_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正文坏号与坏围栏同时出现时，仍按一次引用重写收口。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    malformed_block = '\n```claims\n[{"text": "首版", "evidence_ids": ["E1"]}]\n```\n```claims\n[]'
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response("首版坏号 [E9]" + malformed_block),
            _text_response("重写坏号 [E9]"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert len(llm.calls) == 3
    assert result["outcome"] == "citation_invalid"
    assert result["results"]["knowledge_evidence"]["claims"] == []
    assert result["results"]["knowledge_evidence"]["citations"] == []


def test_discussion_inline_claims_marker_is_not_a_valid_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """行内代码标记不能让讨论回答取得支撑合同。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response(
                '未支撑结论 [E1] ```claims\n[{"text": "结论", "evidence_ids": ["E1"]}]\n```'
            ),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "insufficient_evidence"
    assert "```claims" not in result["message"]
    assert result["results"]["knowledge_evidence"]["claims"] == []
    assert result["results"]["knowledge_evidence"]["citations"] == []


def test_discussion_claims_example_inside_outer_fence_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """四反引号代码块中展示的 claims 示例不参与真实末尾围栏判定。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    content = "````markdown\n```claims\n[]\n```\n````\n\n结论 [E1]" + _claims_block(
        "E1", text="结论"
    )
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response(content),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "supported_answer"
    assert result["message"].startswith("````markdown")
    assert "```claims\n[]" in result["message"]
    assert result["results"]["knowledge_evidence"]["claims"] == [
        {"text": "结论", "evidence_ids": ["E1"]}
    ]


def test_discussion_inline_claims_literal_does_not_hide_trailing_block(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正文中的字面 claims 标记不干扰真正的末尾围栏。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    content = "结论 [E1]，字面标记是 ```claims。" + _claims_block("E1", text="结论")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response(content),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "supported_answer"
    assert result["message"] == "结论 [E1]，字面标记是 ```claims。"
    assert result["results"]["knowledge_evidence"]["claims"] == [
        {"text": "结论", "evidence_ids": ["E1"]}
    ]


def test_discussion_reference_definition_title_is_not_a_visible_citation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """链接定义标题中的 E 编号不渲染为正文，不能支撑论断。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    hidden_reference = '[refs]: https://example.com "background [E1]"'
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response(
                hidden_reference + "\n\n正文没有可见编号" + _claims_block("E1", text="结论")
            ),
            _text_response(
                hidden_reference + "\n\n重写仍无可见编号" + _claims_block("E1", text="结论")
            ),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert len(llm.calls) == 2
    assert result["outcome"] == "insufficient_evidence"
    assert result["results"]["knowledge_evidence"]["claims"] == []
    assert result["results"]["knowledge_evidence"]["citations"] == []


def test_discussion_explicit_evidence_link_label_is_visible_citation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """显式证据链接的可见标签可支撑对应讨论论断。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    content = "检索支持该结论 [E1](#evidence-9-E1)." + _claims_block("E1", text="检索支持该结论")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response(content),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "supported_answer"
    assert result["message"] == "检索支持该结论 [E1](#evidence-9-E1)."
    assert result["results"]["knowledge_evidence"]["claims"] == [
        {"text": "检索支持该结论", "evidence_ids": ["E1"]}
    ]


@pytest.mark.parametrize(
    "body",
    [
        "[E\n\n1]",
        "[E\n1]",
        "[E  \n1]",
        "[E![x](https://example.com/x.png)1]",
    ],
)
def test_visible_citation_ids_do_not_join_through_inline_boundaries(body: str) -> None:
    """段落、软硬换行和图片不能把分隔字符拼成一个可见 E 编号。"""
    from src.control.agent_runtime import AgentRuntime

    content = body + '\n\n[refs]: https://example.com "[E1]"'

    assert AgentRuntime._visible_citation_ids(content) == set()


@pytest.mark.parametrize("newline", ["\r\n", "\r", "\n"])
def test_discussion_claims_line_mapping_does_not_split_u2028(
    monkeypatch: pytest.MonkeyPatch,
    newline: str,
) -> None:
    """U+2028 不是 CommonMark 换行，不能错位末尾 claims 围栏。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    claims = json.dumps([{"text": "结论", "evidence_ids": ["E1"]}], ensure_ascii=False)
    content = "结论 [E1]\u2028解释" + f"{newline}```claims{newline}{claims}{newline}```"
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response(content),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "supported_answer"
    assert result["results"]["knowledge_evidence"]["claims"] == [
        {"text": "结论", "evidence_ids": ["E1"]}
    ]


def test_discussion_claim_for_budget_omitted_tool_payload_is_insufficient(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """trace 保留 E2，但实际回灌工具 JSON 已裁掉 E2 时不能据此支撑。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    monkeypatch.setenv("AGENT_TOOL_RESULT_MAX_CHARS", "1000")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "q1"}),
            _tool_call_response("search_knowledge", {"query": "q2"}),
            _text_response("没有编号"),
            _text_response("被裁证据结论 [E2]" + _claims_block("E2")),
        ]
    )
    results = [
        _evidence_result(content="短证据"),
        _evidence_result(evidence_id="E2", chunk_id="c2", content="x" * 5000),
    ]
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": results}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "insufficient_evidence"
    assert result["results"]["knowledge_evidence"]["evidence_count"] == 2
    assert result["results"]["knowledge_evidence"]["claims"] == []
    assert result["results"]["knowledge_evidence"]["citations"] == []


def test_discussion_retry_explicit_empty_claims_is_insufficient(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重写才显式写 [] 时，即使仍无编号也必须收口证据不足而非引用错误。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response("没有编号"),
            _text_response("仍无编号\n```claims\n[]\n```"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert len(llm.calls) == 3
    assert result["status"] == "success"
    assert result["outcome"] == "insufficient_evidence"
    assert "没有足以支撑回答的论断" in result["message"]
    assert result["results"]["knowledge_evidence"]["citations"] == []
    assert result["results"]["knowledge_evidence"]["claims"] == []


def test_discussion_retry_allows_explicit_no_support_without_forced_citation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """历史式字面占位重写可显式声明无支撑，不受强制引用提示误导。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response("没有可用证据 [E#]"),
            _text_response("检索材料仅覆盖无关定义，不能回答该问题\n```claims\n[]\n```"),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert len(llm.calls) == 3
    coverage_rule = "描述召回或解释其无关不是对用户问题的回答"
    system_note = llm.calls[0]["messages"][0]["content"]
    assert "[E#] 只是格式说明" in system_note
    assert coverage_rule in system_note
    retry_note = llm.calls[2]["messages"][-1]["content"]
    assert "claims JSON 围栏写 []，无需引用" in retry_note
    assert coverage_rule in retry_note
    assert "至少引用一条" not in retry_note
    assert "有证据支撑时可以使用实际编号，例如 [E1]" in retry_note
    assert result["outcome"] == "insufficient_evidence"
    assert result["results"]["knowledge_evidence"]["citations"] == []
    assert result["results"]["knowledge_evidence"]["claims"] == []


@pytest.mark.parametrize(
    ("retried", "expected_outcome"),
    [
        ("仍然没有引用", "citation_invalid"),
        ("错误引用 [E9]", "citation_invalid"),
        ("有编号但无支撑论断 [E1]", "insufficient_evidence"),
    ],
)
def test_discussion_retry_uses_same_citation_and_claim_contract(
    monkeypatch: pytest.MonkeyPatch,
    retried: str,
    expected_outcome: str,
) -> None:
    """重写仍须先过编号，再过论断支撑，不能只修其中一层。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "设计"}),
            _text_response("初答没有编号"),
            _text_response(retried),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert len(llm.calls) == 3
    assert result["outcome"] == expected_outcome
    package = result["results"]["knowledge_evidence"]
    assert package["citations"] == []
    assert package["claims"] == []


def test_successful_empty_search_reports_insufficient_evidence(monkeypatch):
    """检索成功但零证据时给固定话术，不依赖模型自行“猜没有”。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "冷门问题"}),
            _text_response("我猜没有证据"),
        ]
    )
    empty = {
        "status": "success",
        "type": "knowledge_evidence",
        "query": "冷门问题",
        "evidence": [],
        "sources": [],
        "evidence_count": 0,
        "retrieval_status": "no_results",
        "message": "当前知识库没有检索到相关证据。",
        "outcome": "insufficient_evidence",
        "continue_tool_loop": True,
    }
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": empty}))

    result = runtime.execute("冷门问题")

    assert result["status"] == "success"
    assert result["outcome"] == "insufficient_evidence"
    assert "当前知识库没有检索到相关证据" in result["message"]
    assert "检索范围：冷门问题" in result["message"]
    assert len(llm.calls) == 2  # 不做引用重试


def test_failed_then_empty_search_stays_unavailable(monkeypatch):
    """一次故障加一次成功空结果仍报不可用：不能把未覆盖的检索说成没有证据。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "q1"}),
            _tool_call_response("search_knowledge", {"query": "q2"}),
            _text_response("没有证据"),
        ]
    )
    failed = {
        "status": "error",
        "type": "knowledge_evidence",
        "query": "q1",
        "outcome": "knowledge_unavailable",
        "message": "知识检索服务暂时不可用，请稍后重试。",
        "continue_tool_loop": True,
    }
    empty = {
        "status": "success",
        "type": "knowledge_evidence",
        "query": "q2",
        "evidence": [],
        "sources": [],
        "evidence_count": 0,
        "outcome": "insufficient_evidence",
        "continue_tool_loop": True,
    }
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": [failed, empty]}))

    result = runtime.execute("两次检索")

    assert result["status"] == "error"
    assert result["outcome"] == "knowledge_unavailable"
    assert result["message"] == "知识检索服务暂时不可用，请稍后重试。"


def test_service_failure_reports_unavailable_not_missing_evidence(monkeypatch):
    """检索服务不可用时用固定不可用话术，覆盖模型可能编造的“没有证据”。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "TP53"}),
            _text_response("知识库里没有证据"),
        ]
    )
    failed = {
        "status": "error",
        "type": "knowledge_evidence",
        "query": "TP53",
        "outcome": "knowledge_unavailable",
        "message": "知识检索服务暂时不可用，请稍后重试。",
        "retrieval_error_reason": "service_failure",
        "continue_tool_loop": True,
    }
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": failed}))

    result = runtime.execute("TP53")

    assert result["status"] == "error"
    assert result["outcome"] == "knowledge_unavailable"
    assert result["message"] == "知识检索服务暂时不可用，请稍后重试。"


def test_knowledge_backend_off_reports_disabled(monkeypatch):
    """后端显式关闭时，检索调用返回禁用文案与独立 outcome。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [_tool_call_response("search_knowledge", {"query": "TP53"}), _text_response("不应重试")]
    )
    workflow = FakeWM({})
    workflow.knowledge_backend = SimpleNamespace(
        settings=SimpleNamespace(backend="off"), backends={}
    )
    runtime, _ = _make_runtime(llm, workflow)

    result = runtime.execute("TP53")

    assert result["status"] == "error"
    assert result["outcome"] == "knowledge_disabled"
    assert "知识库已禁用" in result["message"]


def test_knowledge_prompt_states_partial_coverage(monkeypatch):
    """部分证据只支持部分判断时，提示须要求说明覆盖边界。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    from src.control.tools import build_system_prompt

    prompt = build_system_prompt()

    assert "only part of the question" in prompt
    assert "which remain uncovered" in prompt


def test_knowledge_backend_unavailable_reports_unconfigured(monkeypatch):
    """选择的本地后端未装配时，检索调用返回未配置文案。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [_tool_call_response("search_knowledge", {"query": "TP53"}), _text_response("不应重试")]
    )
    workflow = FakeWM({})
    workflow.knowledge_backend = SimpleNamespace(
        settings=SimpleNamespace(backend="local"), backends={"remote": object()}
    )
    runtime, _ = _make_runtime(llm, workflow)

    result = runtime.execute("TP53")

    assert result["status"] == "error"
    assert result["outcome"] == "knowledge_unconfigured"
    assert "知识库未配置" in result["message"]


def test_run_analysis_merges_regex_params_from_user_input():
    llm = FakeLLM([_tool_call_response("run_analysis", {"analysis_type": "single_cell"})])
    wm = FakeWM({"run_analysis": {"status": "success", "message": "ok"}})
    runtime, wm = _make_runtime(llm, wm)

    runtime.execute("分析 data/pbmc.csv 的单细胞聚类")

    params = wm.calls[0][1]["params"]
    assert params.get("input_files") == ["data/pbmc.csv"]


def test_router_hint_injected_into_system_prompt():
    """传入 router 时，分类与最佳实践出现在 system prompt。"""
    from src.control.agent_runtime import AgentRuntime

    class FakeRouter:
        def hint(self, user_input):
            return {
                "modality": "analysis",
                "skill": "differential_expression",
                "best_practices": "DEG 分析建议先做质控",
            }

    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object(), router=FakeRouter())
    messages = rt._build_messages("差异表达", {}, hint=rt.router.hint("差异表达"))
    assert "任务路由提示" in messages[0]["content"]
    assert "analysis" in messages[0]["content"]
    assert "DEG 分析建议先做质控" in messages[0]["content"]


def test_discussion_blocks_execution_tools(monkeypatch):
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search_knowledge")
    llm = FakeLLM(
        [
            _tool_call_response(
                "run_analysis",
                {"analysis_type": "differential_expression", "question": "做差异"},
            ),
            _text_response("只读讨论回答 [E1]" + _claims_block("E1")),
            _text_response("只读讨论回答 [E1]" + _claims_block("E1")),
        ]
    )
    runtime, wm = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("比较两组差异", discussion=True)

    assert result["message"] == "只读讨论回答 [E1]"
    assert len(llm.calls) == 3
    assert wm.calls[0][0] == "search_knowledge"
    assert [schema["function"]["name"] for schema in llm.calls[0]["tools"]] == ["search_knowledge"]
    assert llm.calls[1]["tool_choice"] == "none"
    system = llm.calls[0]["messages"][0]["content"]
    assert "只读方法讨论" in system
    assert "找簇 marker" in system
    assert "条件差异" in system
    assert "[E#]" in system
    assert "哪项事实改变了判断" in system
    assert "本会话已明确的事实" in system
    assert "不生成执行确认卡" in system
    assert [message["role"] for message in llm.calls[1]["messages"][-3:]] == [
        "assistant",
        "tool",
        "user",
    ]


def test_discussion_history_context_preserved_verbatim():
    llm = FakeLLM([_text_response("更新后的建议")])
    runtime, _ = _make_runtime(llm, FakeWM({}))
    history = [
        {"role": "user", "content": "每组有三个供体"},
        {"role": "assistant", "content": "建议 pseudobulk [E1]"},
    ]

    runtime.execute(
        "修正：每组的三个样本只是同一供体分装的技术重复",
        context={"history": history},
        discussion=True,
    )

    messages = llm.calls[0]["messages"]
    assert {"role": "assistant", "content": "建议 pseudobulk [E1]"} in messages
    assert messages[-1]["content"] == "修正：每组的三个样本只是同一供体分装的技术重复"


def test_discussion_llm_exception_does_not_fall_back():
    class BoomLLM:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    raise RuntimeError("api down")

    runtime, wm = _make_runtime(BoomLLM())

    result = runtime.execute("讨论方法", discussion=True)

    assert wm.fallback_calls == []
    assert result["status"] == "error"
    assert "只读讨论暂时不可用" in result["message"]


def test_discussion_without_llm_does_not_fall_back():
    from src.control.agent_runtime import AgentRuntime

    runtime = AgentRuntime(llm_client=None, model="fake", workflow_manager=FakeWM({}))

    result = runtime.execute("讨论方法", discussion=True)

    assert result["status"] == "error"
    assert "只读讨论模式不可用" in result["message"]


def test_public_discussion_query_strips_local_details():
    from src.control.agent_runtime import (
        PUBLIC_DISCUSSION_QUERY_FALLBACK,
        public_discussion_query,
    )

    query = public_discussion_query(
        "肝癌项目 A 比较 D:/project/sample_01.csv 中 donor 12 的 pseudobulk 差异表达方法"
    )

    assert "D:/project" not in query
    assert "sample_01.csv" not in query
    assert "donor 12" not in query
    assert "肝癌" not in query
    assert "pseudobulk" in query
    assert "差异表达" in query
    assert "DESeq2" in public_discussion_query("用 DESeq2 做 pseudobulk 比较")
    assert public_discussion_query("scRNA-seq pseudobulk") == "scRNA-seq pseudobulk"
    assert public_discussion_query("C:/Users/me/private.h5ad") == PUBLIC_DISCUSSION_QUERY_FALLBACK


def test_discussion_remote_search_redacts_query(monkeypatch):
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _tool_call_response(
                "search_knowledge",
                {"query": "D:/data/sample_07.csv 的 pseudobulk 方法"},
            ),
            _text_response("基于 [E1] 的方法讨论" + _claims_block("E1")),
        ]
    )
    wm = FakeWM(
        {
            "search_knowledge": {
                "status": "success",
                "type": "knowledge_evidence",
                "evidence": [{"evidence_id": "E1", "content": "x"}],
                "sources": [],
                "evidence_count": 1,
                "continue_tool_loop": True,
            }
        }
    )
    wm.knowledge_backend = SimpleNamespace(
        settings=SimpleNamespace(
            backend="remote", remote_url="https://knowledge.example", remote_token="token"
        )
    )
    runtime, wm = _make_runtime(llm, wm)

    runtime.execute("比较两组", discussion=True)

    query = wm.calls[0][1]["query"]
    assert "D:/data" not in query
    assert "sample_07.csv" not in query
    assert "pseudobulk" in query


def test_discussion_without_tool_call_auto_searches(monkeypatch):
    """讨论模式无工具调用时，自动补一次 search_knowledge。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")

    llm = FakeLLM(
        [
            _text_response("基于 [E1] 的方法讨论" + _claims_block("E1")),
            _text_response("基于 [E1] 的方法讨论" + _claims_block("E1")),
        ]
    )
    runtime, _ = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("讨论方法", discussion=True)

    assert runtime.workflow_manager.calls[0][0] == "search_knowledge"
    assert len(llm.calls) == 2
    assert result["message"] == "基于 [E1] 的方法讨论"


def test_discussion_exact_comparison_signal_returns_fixed_question_without_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """检索前收到应用约定的完整信号时，直接显示固定追问。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    signal = "[[CELLSPATIO_COMPARISON_GOAL_CLARIFICATION]]"
    question = (
        "请先明确比较目标：你是想找细胞亚群的簇 marker，还是比较同一细胞类型在不同条件下的表达？"
    )
    llm = FakeLLM([_text_response(signal, finish_reason="stop")])
    runtime, wm = _make_runtime(llm)

    result = runtime.execute("这两组细胞怎么比较", discussion=True)

    assert wm.calls == []
    assert len(llm.calls) == 1
    assert result == {
        "status": "success",
        "type": "general_response",
        "message": question,
    }


@pytest.mark.parametrize(
    ("content", "finish_reason"),
    [
        ("[[CELLSPATIO_COMPARISON_GOAL_CLARIFICATION]]\n额外文字", "stop"),
        ("[[CELLSPATIO_COMPARISON_GOAL_CLARIFICATION]]", "length"),
        ("[[CELLSPATIO_COMPARISON_GOAL_CLARIFICATION]]", "tool_calls"),
    ],
)
def test_discussion_nonexact_or_truncated_signal_keeps_automatic_search(
    monkeypatch: pytest.MonkeyPatch,
    content: str,
    finish_reason: str,
) -> None:
    """额外正文、显式截断或异常结束原因都不能绕过检索门禁。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    llm = FakeLLM(
        [
            _text_response(content, finish_reason=finish_reason),
            _text_response("基于 [E1] 的方法讨论" + _claims_block("E1")),
        ]
    )
    runtime, wm = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("这两组细胞怎么比较", discussion=True)

    assert [call[0] for call in wm.calls] == ["search_knowledge"]
    assert result["outcome"] == "supported_answer"
    assert result["message"] == "基于 [E1] 的方法讨论"


def test_plain_chat_does_not_interpret_comparison_signal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """控制信号只在只读方法讨论中处理，普通对话原样返回模型正文。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    signal = "[[CELLSPATIO_COMPARISON_GOAL_CLARIFICATION]]"
    llm = FakeLLM([_text_response(signal, finish_reason="stop")])
    runtime, wm = _make_runtime(llm)

    result = runtime.execute("解释这个标记", discussion=False)

    assert wm.calls == []
    assert result["message"] == signal


def test_discussion_signal_after_search_keeps_evidence_and_citation_gates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """已经发生检索后，即使正文是信号也必须走原有证据与引用收口。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")
    signal = "[[CELLSPATIO_COMPARISON_GOAL_CLARIFICATION]]"
    llm = FakeLLM(
        [
            _tool_call_response("search_knowledge", {"query": "比较方法"}),
            _text_response(signal, finish_reason="stop"),
            _text_response("仍未引用"),
        ]
    )
    runtime, wm = _make_runtime(llm, FakeWM({"search_knowledge": _evidence_result()}))

    result = runtime.execute("这两组细胞怎么比较", discussion=True)

    assert [call[0] for call in wm.calls] == ["search_knowledge"]
    assert result["outcome"] == "citation_invalid"
    assert result["message"] != signal


def test_remote_without_url_or_token_reports_unconfigured(monkeypatch):
    """远程后端缺 URL 或 token 时，应报未配置而非静默失败。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")

    llm = FakeLLM([_tool_call_response("search_knowledge", {"query": "TP53"})])
    workflow_manager = FakeWM({})
    workflow_manager.knowledge_backend = SimpleNamespace(
        settings=SimpleNamespace(backend="remote", remote_url=None, remote_token=None),
        backends={"remote": object()},
    )
    runtime, _ = _make_runtime(llm, workflow_manager)

    result = runtime.execute("TP53")

    assert result["outcome"] == "knowledge_unconfigured"
    assert result["type"] == "general_response"


def test_discussion_auto_search_reports_disabled(monkeypatch):
    """讨论模式补检索遇到禁用后端时，应保留 knowledge_disabled。"""
    monkeypatch.setenv("AGENT_KNOWLEDGE_TOOL", "search")

    llm = FakeLLM([_text_response("讨论回答 [E1]")])
    workflow_manager = FakeWM({})
    workflow_manager.knowledge_backend = SimpleNamespace(settings=SimpleNamespace(backend="off"))
    runtime, _ = _make_runtime(llm, workflow_manager)

    result = runtime.execute("讨论方法", discussion=True)

    assert result["outcome"] == "knowledge_disabled"


def test_buffered_answer_disconnect_preserves_partial_result():
    """缓冲模式下前端断开，仍保留已生成正文与结果。"""
    runtime, _ = _make_runtime(FakeLLM([]), FakeWM({}))
    result = {
        "status": "success",
        "type": "general_response",
        "message": "半截",
        "results": {"knowledge_evidence": {"evidence": []}},
    }

    aborted = runtime._emit_buffered(result, lambda _: False, True)

    assert aborted["status"] == "aborted"
    assert aborted["message"] == "半截"
    assert aborted["results"] == result["results"]


def test_router_none_keeps_system_prompt_unchanged():
    """router=None 时 system prompt 与原状一致（无路由段）。"""
    from src.control.agent_runtime import AgentRuntime
    from src.control.tools import SYSTEM_PROMPT

    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object())
    messages = rt._build_messages("差异表达", {})
    assert messages[0]["content"] == SYSTEM_PROMPT
    assert rt.router is None


def test_router_hint_failure_does_not_block():
    """hint 抛异常时 execute 不被阻断（降级为无提示）。"""
    from src.control.agent_runtime import AgentRuntime

    class BrokenRouter:
        def hint(self, user_input):
            raise RuntimeError("kg down")

    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object(), router=BrokenRouter())
    assert rt._route_hint("任意输入") is None


def test_build_messages_general_hint_not_injected():
    """hint modality=general 时 system prompt 保持原样（不追加路由段）。"""
    from src.control.agent_runtime import AgentRuntime
    from src.control.tools import SYSTEM_PROMPT

    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object())
    messages = rt._build_messages(
        "差异表达", {}, hint={"modality": "general", "skill": None, "best_practices": None}
    )
    assert messages[0]["content"] == SYSTEM_PROMPT


class _ScriptedRouter:
    """同时实现 hint() 与 read_analysis_plan() 的路由器替身。"""

    def __init__(self, modality="analysis", output=None, raise_on_plan=False, best_practices=None):
        self.modality = modality
        self.output = output
        self.raise_on_plan = raise_on_plan
        self.best_practices = best_practices
        self.plan_calls: list[str] = []
        self.plan_best_practices: list[str | None] = []

    def hint(self, user_input):
        return {
            "modality": self.modality,
            "skill": None,
            "best_practices": self.best_practices,
        }

    def read_analysis_plan(self, user_input, *, best_practices=None):
        self.plan_calls.append(user_input)
        self.plan_best_practices.append(best_practices)
        if self.raise_on_plan:
            raise RuntimeError("classifier down")
        return self.output


def test_skill_plan_none_without_router():
    """router=None 时不产方案也不报错（离线路径保持原状）。"""
    from src.control.agent_runtime import AgentRuntime

    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object())
    assert rt._skill_plan("对这份数据做差异表达分析", "differential_expression") is None


def test_skill_plan_returns_output_for_analysis_input():
    """分析类输入只调用方案读取，不触发生命周期路由。"""
    from src.control.agent_runtime import AgentRuntime

    plan = {"analysis_type": "differential_expression", "plan": ["质控", "DESeq2"]}
    router = _ScriptedRouter(output=plan, best_practices="优先 DESeq2")
    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object(), router=router)

    assert rt._skill_plan("对这份数据做差异表达分析", "differential_expression") == plan
    assert router.plan_calls == ["对这份数据做差异表达分析"]
    assert router.plan_best_practices == ["优先 DESeq2"]


def test_skill_plan_skips_non_analysis_modality():
    """非分析类输入不读取分析方案。"""
    from src.control.agent_runtime import AgentRuntime

    router = _ScriptedRouter(modality="fetch", output={"query": "x", "count": 0})
    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object(), router=router)

    assert rt._skill_plan("帮我下载 GSE123456 数据集", "differential_expression") is None
    assert router.plan_calls == []


def test_skill_plan_degrades_on_failure_and_mismatch():
    """方案读取异常或 analysis_type 不一致时一律降级为 None。"""
    from src.control.agent_runtime import AgentRuntime

    class ErrorRouter(_ScriptedRouter):
        def read_analysis_plan(self, user_input, *, best_practices=None):
            self.plan_calls.append(user_input)
            raise RuntimeError("boom")

    class MismatchRouter(_ScriptedRouter):
        def read_analysis_plan(self, user_input, *, best_practices=None):
            self.plan_calls.append(user_input)
            return {"analysis_type": "single_cell", "plan": ["聚类"]}

    routers = [
        _ScriptedRouter(raise_on_plan=True),
        ErrorRouter(),
        MismatchRouter(),
        _ScriptedRouter(output={"analysis_type": "differential_expression"}),
    ]
    for router in routers:
        rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object(), router=router)
        assert rt._skill_plan("对这份数据做差异表达分析", "differential_expression") is None


def test_skill_plan_failure_log_describes_plan_read(caplog):
    """方案读取异常应使用准确诊断名称，避免误报为技能路由失败。"""
    from src.control.agent_runtime import AgentRuntime

    caplog.set_level(logging.WARNING, logger="src.control.agent_runtime")
    router = _ScriptedRouter(raise_on_plan=True)
    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object(), router=router)

    assert rt._skill_plan("对这份数据做差异表达分析", "differential_expression") is None
    assert "analysis plan read failed, continue without plan: classifier down" in caplog.text
    assert "skill route failed" not in caplog.text


def _analysis_runtime(router, wm_results=None):
    """构造一个只回放一次 run_analysis tool-call 的 runtime。"""
    from src.control.agent_runtime import AgentRuntime

    llm = FakeLLM(
        [_tool_call_response("run_analysis", {"analysis_type": "differential_expression"})]
    )
    wm = FakeWM({"run_analysis": (wm_results or {"status": "needs_input", "message": "缺输入"})})
    return AgentRuntime(llm_client=llm, model="m", workflow_manager=wm, router=router), wm


def test_run_analysis_injects_skill_plan_without_polluting_context():
    """生产接线：方案挂进 params；用户的 HITL context 不得被写入 script_approved。"""
    plan = {
        "analysis_type": "differential_expression",
        "required_inputs": ["表达矩阵"],
        "plan": ["质控", "DESeq2"],
    }
    router = _ScriptedRouter(output=plan)
    runtime, wm = _analysis_runtime(router)

    context = {"downloaded_assets": [{"access_path": "counts.csv"}]}
    result = runtime.execute("对这份数据做差异表达分析", context=context)

    assert result["status"] == "needs_input"
    assert wm.calls[0][1]["params"]["skill_plan"] == plan
    assert "script_approved" not in context


def test_run_analysis_route_failure_keeps_params_and_dispatch():
    """方案读取炸了也不影响分析下发：params 无 skill_plan，终态照常返回。"""
    router = _ScriptedRouter(raise_on_plan=True)
    runtime, wm = _analysis_runtime(router)

    result = runtime.execute("对这份数据做差异表达分析", context={})

    assert wm.calls[0][0] == "run_analysis"
    assert "skill_plan" not in wm.calls[0][1]["params"]
    assert result["status"] == "needs_input"


def test_build_messages_no_history_cap():
    """废除 MAX_HISTORY=10：15 条历史应全部进入 messages。"""
    from src.control.agent_runtime import AgentRuntime

    wm = object.__new__(type("W", (), {}))  # 不会被用到
    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=wm)
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(15)
    ]
    out = rt._build_messages("最新问题", {"history": history})
    assert out[0]["role"] == "system"
    assert out[-1] == {"role": "user", "content": "最新问题"}
    # 15 条历史 + 1 条 system + 1 条当前输入
    assert len(out) == 17
    assert out[1]["content"] == "m0"
    assert out[-2]["content"] == "m14"


def test_build_messages_injects_checkpoint_after_system():
    """context.summary 存在时，在 system 之后、历史之前注入 checkpoint。"""
    from src.control.agent_runtime import AgentRuntime

    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object())
    history = [{"role": "user", "content": "旧问题"}, {"role": "assistant", "content": "旧回答"}]
    out = rt._build_messages("新问题", {"history": history, "summary": "## 目标\n做差异"})
    assert out[0]["role"] == "system"
    assert out[1]["role"] == "user"
    assert "<conversation-checkpoint>" in out[1]["content"]
    assert "做差异" in out[1]["content"]
    assert out[2] == {"role": "user", "content": "旧问题"}
    assert out[-1] == {"role": "user", "content": "新问题"}


def test_build_messages_without_summary_has_no_checkpoint():
    from src.control.agent_runtime import AgentRuntime

    rt = AgentRuntime(llm_client=None, model="m", workflow_manager=object())
    out = rt._build_messages("q", {"history": [{"role": "user", "content": "a"}]})
    assert len(out) == 3  # system + history + 当前输入
    assert not any("<conversation-checkpoint>" in str(m.get("content")) for m in out)


def test_qc_plan_and_hint_do_not_call_shared_router():
    """受控 QC 不走最佳实践查询或带 teardown 的技能生命周期。"""
    from src.control.agent_runtime import AgentRuntime

    class ForbiddenRouter:
        def hint(self, user_input):
            raise AssertionError("QC must not query shared KG")

        def route(self, user_input, context):
            raise AssertionError("QC must not write skill KG")

    rt = AgentRuntime(None, "m", object(), ForbiddenRouter())
    assert rt._route_hint("单细胞 RNA 分析")["best_practices"] is None
    plan = rt._skill_plan("单细胞 RNA 分析", "single_cell")
    assert plan["analysis_type"] == "single_cell"
    assert "不执行过滤、聚类或注释" in str(plan["plan"])


def test_qc_results_and_artifacts_do_not_enter_model_history():
    """持久化 results 不是授权模型读取的摘要。"""
    rt, _ = _make_runtime(None)
    out = rt._build_messages(
        "继续",
        {
            "history": [
                {
                    "role": "assistant",
                    "content": "QC 等待审阅",
                    "results": {
                        "qc": {"private": "CELL_SECRET"},
                        "qc_artifacts": {"x": "PRIVATE_PATH"},
                    },
                }
            ]
        },
    )
    assert "CELL_SECRET" not in str(out) and "PRIVATE_PATH" not in str(out)
    assert out[1] == {"role": "assistant", "content": "QC 等待审阅"}


def test_knowledge_history_keeps_claims_but_strips_evidence_and_sources():
    """后续轮次只带正文/引用/显式论断，证据原文与来源路径不进入模型上下文。"""
    from src.control import compact

    rt, _ = _make_runtime(None)
    history = compact.prepare_history(
        [
            {
                "role": "assistant",
                "content": "TP53 是抑癌基因 [E1]",
                "results": {
                    "knowledge_evidence": {
                        "outcome": "supported_answer",
                        "evidence": [{"evidence_id": "E1", "content": "SECRET_CHUNK"}],
                        "sources": [{"file_path": "PRIVATE_PATH"}],
                        "claims": [{"text": "TP53 是抑癌基因", "evidence_ids": ["E1"]}],
                    }
                },
            }
        ]
    )
    out = rt._build_messages("继续", {"history": history})

    rendered = str(out)
    assert "SECRET_CHUNK" not in rendered and "PRIVATE_PATH" not in rendered
    assert "结构化论断" in out[1]["content"]
    assert "TP53 是抑癌基因 [E1]" in out[1]["content"]


def test_knowledge_history_preserves_citations_across_turns():
    """历史消息各自保留引用；后续轮次不覆盖旧消息出处。"""
    from src.control import compact

    rt, _ = _make_runtime(None)
    history = compact.prepare_history(
        [
            {
                "role": "assistant",
                "content": "旧建议 [E1]",
                "results": {
                    "knowledge_evidence": {
                        "outcome": "supported_answer",
                        "evidence": [{"evidence_id": "E1", "content": "OLD_SECRET"}],
                        "sources": [],
                        "claims": [],
                    }
                },
            },
            {
                "role": "assistant",
                "content": "新建议 [E1]",
                "results": {
                    "knowledge_evidence": {
                        "outcome": "supported_answer",
                        "evidence": [{"evidence_id": "E1", "content": "NEW_SECRET"}],
                        "sources": [],
                        "claims": [],
                    }
                },
            },
        ]
    )
    out = rt._build_messages("继续", {"history": history})

    rendered = str(out)
    assert "OLD_SECRET" not in rendered and "NEW_SECRET" not in rendered
    assert "旧建议 [E1]" in out[1]["content"]
    assert "新建议 [E1]" in out[2]["content"]
