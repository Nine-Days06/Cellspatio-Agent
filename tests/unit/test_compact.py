"""compact 纯函数单元测试：token 估算、历史裁剪、阈值判定。"""

import pytest

from src.control import compact
from src.control.compact import (
    SUMMARY_PROMPT,
    TRUNCATION_NOTE,
    context_tokens,
    estimate_tokens,
    maybe_compact,
    prepare_history,
    select_recent,
    should_compact,
    summarize,
)


def test_estimate_tokens_is_len_div_four():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 1


def test_prepare_history_truncates_long_content_with_note():
    long = "x" * (compact.TOOL_OUTPUT_MAX_CHARS + 500)
    out = prepare_history([{"role": "user", "content": long}])
    assert len(out[0]["content"]) == compact.TOOL_OUTPUT_MAX_CHARS + len(TRUNCATION_NOTE)
    assert out[0]["content"].endswith(TRUNCATION_NOTE)


def test_prepare_history_returns_equal_copy_for_short_message():
    src = [{"role": "user", "content": "做差异表达"}]
    out = prepare_history(src)
    assert out == src  # 既有测试断言 history 内容等值
    assert out[0] is not src[0]  # 但是副本，避免污染原对象


def test_prepare_history_replaces_selected_cluster_answer_with_placeholder():
    """带所选簇的答复只留位置；正文、论断与来源不进入下一轮或压缩输入。"""
    messages = [
        {"role": "user", "content": "讨论这个簇"},
        {
            "role": "assistant",
            "content": "TEST_CLUSTER_MARKER_17 3.42 复述",
            "results": {
                "selected_cluster": {"run_id": "run-a", "version": "v"},
                "knowledge_evidence": {"claims": ["CD3D 高表达"]},
            },
        },
        {"role": "user", "content": "继续"},
    ]

    prepared = prepare_history(messages)

    assert len(prepared) == len(messages)
    assert prepared[1]["content"] == compact.SELECTED_CLUSTER_PLACEHOLDER
    assert prepared[1]["results"] is None
    assert "TEST_CLUSTER_MARKER_17" not in str(prepared)
    assert "CD3D" not in str(prepared)
    assert prepared[0] == messages[0] and prepared[2] == messages[2]


@pytest.mark.parametrize(
    "outcome", ["supported_answer", "insufficient_evidence", "citation_invalid"]
)
def test_prepare_history_strips_evidence_but_keeps_claims(outcome):
    """三类终态都只把显式论断带入后续上下文，证据正文与来源留在落库层。

    剥离逻辑与 outcome 无关；三种取值覆盖 ticket 列出的终态。
    """
    src = [
        {
            "role": "assistant",
            "content": "答 [E1]",
            "results": {
                "knowledge_evidence": {
                    "outcome": outcome,
                    "evidence": [{"evidence_id": "E1", "content": "SECRET"}],
                    "sources": [{"file_path": "PRIVATE"}],
                    "claims": [{"text": "论断", "evidence_ids": ["E1"]}],
                }
            },
        }
    ]

    out = prepare_history(src)

    assert "SECRET" not in str(out) and "PRIVATE" not in str(out)
    assert out[0]["results"] is None
    assert "结构化论断" in out[0]["content"]
    assert "论断 [E1]" in out[0]["content"]


@pytest.mark.parametrize(
    "content",
    [
        "答 [E1]\n\n**已检索到的证据**\n- [E1] A paper（2024）：片段",
        "答 [E1]\n\n**来源**\n- 38947524 /data/raw/paper.pdf",
    ],
)
def test_prepare_history_strips_legacy_evidence_blocks(content):
    """旧版落库正文里的证据清单/来源路径不再进入后续上下文。"""
    out = prepare_history([{"role": "assistant", "content": content}])

    assert "答 [E1]" in out[0]["content"]
    assert "已检索到的证据" not in out[0]["content"]
    assert "A paper" not in out[0]["content"]
    assert "/data/raw/paper.pdf" not in out[0]["content"]


def test_prepare_history_keeps_source_heading_with_following_prose():
    """正文中间讨论“来源”逻辑时不能误删后文。"""
    content = "答 [E1]\n\n**来源**\n这里讨论来源可靠性，后面仍是回答。"

    out = prepare_history([{"role": "assistant", "content": content}])

    assert "这里讨论来源可靠性" in out[0]["content"]


def test_select_recent_within_budget_keeps_all():
    window = [{"role": "user", "content": "abcd"}]
    older, recent = select_recent(window, budget=100)
    assert older == []
    assert recent == window


def test_select_recent_empty_window():
    assert select_recent([], budget=10) == ([], [])


def test_select_recent_keeps_at_least_one_even_over_budget():
    window = [{"role": "user", "content": "x" * 4000}]
    older, recent = select_recent(window, budget=10)
    assert older == []
    assert len(recent) == 1


def test_select_recent_splits_older_and_recent():
    window = [{"role": "user", "content": "x" * 40}] * 10  # 每条 10 token
    older, recent = select_recent(window, budget=35)
    assert len(older) >= 1
    assert len(recent) >= 1
    assert len(older) + len(recent) == 10
    assert recent == window[len(older) :]  # recent 是尾部


def test_context_tokens_includes_system_summary_and_window():
    summary = "s" * 40  # 10 token
    window = [{"role": "user", "content": "h" * 40}]  # 10 token
    assert context_tokens(summary, window, system="") == 20


def test_context_tokens_ignores_persisted_knowledge_evidence():
    """证据包只供 UI 展开，不参与模型上下文成本。"""
    window = [
        {
            "role": "assistant",
            "content": "回答如下 [E1]",
            "results": {
                "knowledge_evidence": {
                    "evidence": [{"evidence_id": "E1", "content": "x" * 100_000}],
                    "sources": [{"title": "paper"}],
                }
            },
        }
    ]

    assert context_tokens(None, window, system="") == 2


def test_long_conversation_does_not_replay_evidence_packages():
    """多轮证据包落库后，进入上下文窗口的仍只有正文；压缩成本不随证据增长。"""
    messages = [
        {
            "role": "assistant",
            "content": "回答如下 [E1]",
            "results": {
                "knowledge_evidence": {
                    "evidence": [{"evidence_id": "E1", "content": "x" * 200_000}],
                    "sources": [{"file_path": "PRIVATE"}],
                }
            },
        }
        for _ in range(40)
    ]

    prepared = prepare_history(messages)

    assert "x" * 100 not in str(prepared)
    assert "PRIVATE" not in str(prepared)
    assert context_tokens(None, prepared, system="") < 500


def test_should_compact_respects_trigger(monkeypatch):
    monkeypatch.setattr(compact, "TRIGGER", 5)
    assert should_compact("s" * 40, [], system="") is True  # 10 > 5
    assert should_compact("", [], system="") is False


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.message = _FakeMessage(content)


class _FakeResponse:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]


class FakeCompletions:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return _FakeResponse(self.content)


class FakeLLM:
    def __init__(self, content="摘要内容"):
        self.completions = FakeCompletions(content)
        self.chat = type("Chat", (), {"completions": self.completions})()


def test_summarize_builds_prompt_and_returns_text():
    llm = FakeLLM("## 目标\n做差异")
    out = summarize(llm, "m1", None, [{"role": "user", "content": "问题"}])
    assert out == "## 目标\n做差异"
    call = llm.completions.calls[0]
    assert call["model"] == "m1"
    assert call["temperature"] == 0
    assert call["max_tokens"] == 2048
    assert call["messages"][0]["content"] == SUMMARY_PROMPT
    assert "（无）" in call["messages"][1]["content"]
    assert "[user] 问题" in call["messages"][1]["content"]


def test_summarize_includes_prior_summary():
    llm = FakeLLM("新摘要")
    summarize(llm, "m1", "旧摘要", [{"role": "user", "content": "x"}])
    assert "旧摘要" in llm.completions.calls[0]["messages"][1]["content"]


def test_summarize_empty_result_raises():
    with pytest.raises(ValueError):
        summarize(FakeLLM("   "), "m1", None, [{"role": "user", "content": "x"}])


def test_maybe_compact_below_trigger_is_noop(monkeypatch):
    monkeypatch.setattr(compact, "TRIGGER", 10_000)
    called = []
    out = maybe_compact(
        None, 0, [{"role": "user", "content": "hi"}], lambda *a: called.append(a), system=""
    )
    assert out == (None, 0)
    assert called == []


def test_maybe_compact_llm_none_skips(monkeypatch):
    monkeypatch.setattr(compact, "TRIGGER", 1)
    prepared = [{"role": "user", "content": "x" * 40}]
    assert maybe_compact(None, 0, prepared, None, system="") == (None, 0)


def test_maybe_compact_success_advances_offset(monkeypatch):
    monkeypatch.setattr(compact, "TRIGGER", 1)
    monkeypatch.setattr(compact, "RECENT_TOKEN_BUDGET", 20)  # 只留最近 2 条
    prepared = [{"role": "user", "content": "x" * 40} for _ in range(6)]

    def fake(prior, older):
        assert prior is None
        assert older  # 确实有被摘要掉的旧消息
        return "## 目标\n新摘要"

    summary, offset = maybe_compact(None, 0, prepared, fake, system="")
    assert summary == "## 目标\n新摘要"
    assert 0 < offset < 6  # 消化了部分，仍保留近期消息


def test_maybe_compact_exception_falls_back_to_hard_trim(monkeypatch):
    monkeypatch.setattr(compact, "TRIGGER", 1)
    monkeypatch.setattr(compact, "RECENT_TOKEN_BUDGET", 20)
    prepared = [{"role": "user", "content": "x" * 40} for _ in range(6)]

    def boom(prior, older):
        raise RuntimeError("LLM down")

    summary, offset = maybe_compact(None, 0, prepared, boom, system="")
    assert summary is None  # 摘要未变
    assert offset > 0  # 硬截断已推进
    # 截断后不再超阈值，或已保留最后 1 条
    assert (not should_compact(summary, prepared[offset:], system="")) or offset == len(
        prepared
    ) - 1


def test_maybe_compact_empty_llm_result_falls_back(monkeypatch):
    monkeypatch.setattr(compact, "TRIGGER", 1)
    monkeypatch.setattr(compact, "RECENT_TOKEN_BUDGET", 20)
    prepared = [{"role": "user", "content": "x" * 40} for _ in range(6)]
    summary, offset = maybe_compact(None, 0, prepared, lambda p, o: "", system="")
    assert summary is None
    assert offset > 0


def test_should_soft_warn_below_soft_trigger(monkeypatch):
    from src.control.compact import should_soft_warn

    monkeypatch.setattr(compact, "SOFT_TRIGGER", 5)
    assert should_soft_warn("s" * 40, [], system="") is True  # 10 > 5
    assert should_soft_warn("", [], system="") is False
