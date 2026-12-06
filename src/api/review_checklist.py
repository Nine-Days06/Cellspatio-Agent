"""运行详情只读检查清单：派生自已校验事实，不执行阶段也不写库。"""

from __future__ import annotations

from typing import Any

from src.analysis.review_facts import ReviewFacts
from src.stage_defs import CLUSTER, FILTER, MARKER
from src.ui.run_snapshot import RunSnapshot

RECORDED = "recorded"
MISSING = "missing"
CHECK = "check"
INVALIDATED = "invalidated"


def _item(
    item_id: str,
    label: str,
    status: str,
    detail: str,
    sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "status": status,
        "detail": detail,
        "sources": sources or [],
    }


def _review_item(
    stage: str,
    label: str,
    entries: list[tuple[str, ReviewFacts]],
    missing_detail: str,
) -> dict[str, Any]:
    """当前有效记录优先；运行中只说暂不可核对，不把暂停当成失效。"""
    sources = [{"stage": stage, "attempt_id": attempt_id} for attempt_id, _ in entries]
    for _, facts in entries:
        current = facts.current
        if current is not None and _accepted(current):
            return _item(stage, label, RECORDED, "当前有效的人工记录", sources)
        if current is not None:
            return _item(stage, label, CHECK, "当前人工记录为拒绝，需重新核对", sources)
    if any(facts.blocked for _, facts in entries):
        return _item(stage, label, CHECK, "有阶段正在运行，当前记录暂不可核对", sources)
    latest = next((facts for _, facts in reversed(entries) if facts.latest is not None), None)
    if latest is not None:
        reason = latest.review_invalidated_reason or "记录已失效，仅作历史"
        return _item(stage, label, INVALIDATED, reason, sources)
    return _item(stage, label, MISSING, missing_detail, sources)


def _accepted(current: dict[str, Any]) -> bool:
    """复核记录形态随阶段不同；只把明确接受/已选维度当作有效事实。"""
    return (
        current.get("status") == "approved"
        or current.get("accepted") is True
        or current.get("outcome") == "accepted"
        or current.get("decision") == "accepted"
        or "dims" in current
    )


def _input_item(input_summary: dict[str, Any]) -> dict[str, Any]:
    if not input_summary.get("files") or input_summary.get("cells") is None:
        return _item("input", "输入摘要", MISSING, "输入文件或细胞数未记录")
    if input_summary.get("warnings"):
        return _item("input", "输入摘要", CHECK, "输入存在警告，需人工核对")
    return _item("input", "输入摘要", RECORDED, "输入文件与细胞数已记录")


def _background_item(background: dict[str, Any] | None) -> dict[str, Any]:
    missing = [
        label
        for name, label in (
            ("species", "物种"),
            ("tissue", "组织"),
            ("experimental_design", "实验设计"),
        )
        if not (background or {}).get(name)
    ]
    if missing:
        return _item("background", "研究背景", MISSING, f"资料不足：缺少{'、'.join(missing)}")
    return _item("background", "研究背景", RECORDED, "物种、组织与实验设计已记录")


def _filter_item(run: RunSnapshot, qc_facts: ReviewFacts) -> dict[str, Any]:
    """过滤授权取当前 QC 预览的人工结论，不按尝试完成度推断。"""
    sources = [
        {"stage": FILTER.name, "attempt_id": attempt["attempt_id"]}
        for attempt in run.stage_attempts(FILTER.name)
    ]
    current = qc_facts.current
    if current is not None and current.get("status") == "approved":
        return _item(FILTER.name, "过滤授权", RECORDED, "当前预览已人工批准", sources)
    if current is not None:
        return _item(FILTER.name, "过滤授权", CHECK, "当前预览已人工拒绝，需重新预览", sources)
    if qc_facts.blocked:
        return _item(FILTER.name, "过滤授权", CHECK, "有阶段正在运行，当前授权暂不可核对", sources)
    if qc_facts.latest is not None:
        return _item(
            FILTER.name,
            "过滤授权",
            INVALIDATED,
            qc_facts.review_invalidated_reason or "预览授权已失效",
            sources,
        )
    return _item(FILTER.name, "过滤授权", MISSING, "尚无过滤人工授权", sources)


def build_checklist(
    run: RunSnapshot,
    qc_facts: ReviewFacts,
    pca_facts: dict[str, ReviewFacts],
    cluster_facts: dict[str, ReviewFacts],
    marker_facts: dict[str, ReviewFacts],
    input_summary: dict[str, Any],
    background: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """按固定顺序输出检查项；通过只表示证据可核查。"""
    return [
        _input_item(input_summary),
        _review_item("qc", "QC 人工复核", [("qc", qc_facts)], "尚无 QC 人工复核"),
        _filter_item(run, qc_facts),
        _review_item(
            "dimensions",
            "维度选择",
            [(aid, facts) for aid, facts in pca_facts.items()],
            "尚无 PCA 维度人工记录",
        ),
        _review_item(
            CLUSTER.name,
            "聚类复核",
            [(aid, facts) for aid, facts in cluster_facts.items()],
            "尚无聚类人工复核",
        ),
        _review_item(
            MARKER.name,
            "Marker 复核",
            [(aid, facts) for aid, facts in marker_facts.items()],
            "尚无 marker 人工复核",
        ),
        _background_item(background),
    ]
