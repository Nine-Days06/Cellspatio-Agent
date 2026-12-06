"""暂定细胞类型记录：写入前重验候选来源，读取时标注当前或历史。

记录只是研究者的探索性判断，不改变产物、marker 复核或阶段有效性。
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from src.analysis.review_facts import marker_review_facts
from src.api.cluster_candidates import candidate_version, marker_rows, top_markers
from src.ui.run_snapshot import RunSnapshot


def _review_id(marker: dict[str, Any], facts: Any) -> str | None:
    """当前接受的 marker 复核 id；没有则 None。"""
    current = facts.current
    if current is None or current.get("decision") != "accepted":
        return None
    return current.get("review_id")


def current_evidence_version(
    run: RunSnapshot,
    cluster_attempt_id: str,
    marker_attempt_id: str,
    cluster_id: str,
    tissue: str,
) -> str:
    """按当前来源重算候选证据版本；与保存时不一致即视为来源变化。"""
    marker = run.attempt("marker", marker_attempt_id, cluster_attempt_id)
    if marker is None:
        raise HTTPException(404, "marker 关联不存在")
    return candidate_version(
        marker_rows(), [item["symbol"] for item in top_markers(marker, cluster_id)], tissue
    )


def annotate(
    store: Any,
    run: RunSnapshot,
    project_id: str,
    *,
    cluster_attempt_id: str,
    marker_attempt_id: str,
    marker_review_id: str,
    cluster_id: str,
    kind: str,
    label: str,
    reason: str,
    evidence_version: str,
    revision: int,
    root: Any,
) -> dict[str, Any]:
    """重验当前复核与候选证据后追加记录；失败不改任何既有事实。"""
    marker = run.attempt("marker", marker_attempt_id, cluster_attempt_id)
    if marker is None:
        raise HTTPException(404, "marker 关联不存在")
    facts = marker_review_facts(run, marker, root)
    if facts.blocked:
        raise HTTPException(409, "有阶段正在运行；暂不能记录")
    if _review_id(marker, facts) != marker_review_id:
        raise HTTPException(409, "当前 marker 复核已变化，请刷新后重新核对来源")
    background = store.get_project_background(project_id) or {}
    tissue = str(background.get("tissue") or "").strip()
    if not tissue:
        raise HTTPException(409, "研究背景缺少组织；无法核对候选适用性")
    version = current_evidence_version(
        run, cluster_attempt_id, marker_attempt_id, cluster_id, tissue
    )
    if version != evidence_version:
        raise HTTPException(409, "候选证据已变化，请重新生成候选后再记录")
    try:
        return store.stages.record_annotation(
            run["session_id"],
            run["run_id"],
            revision,
            cluster_attempt_id=cluster_attempt_id,
            marker_attempt_id=marker_attempt_id,
            marker_review_id=marker_review_id,
            cluster_id=cluster_id,
            kind=kind,
            label=label,
            reason=reason,
            evidence_version=evidence_version,
        )
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


def history(
    store: Any,
    run: RunSnapshot,
    project_id: str,
    *,
    cluster_attempt_id: str,
    cluster_id: str | None = None,
    root: Any,
) -> list[dict[str, Any]]:
    """全部记录按簇返回；只有来源、复核与证据都一致时才标当前。"""
    annotations = store.stages.list_annotations(
        run["session_id"],
        run["run_id"],
        cluster_attempt_id=cluster_attempt_id,
        cluster_id=cluster_id,
    )
    background = store.get_project_background(project_id) or {}
    tissue = str(background.get("tissue") or "").strip()
    versions: dict[tuple[str, str], str] = {}
    facts_cache: dict[str, Any] = {}
    result = []
    for item in annotations:
        key = (item["marker_attempt_id"], item["cluster_id"])
        if tissue and key not in versions:
            marker = run.attempt("marker", item["marker_attempt_id"], cluster_attempt_id)
            if marker is None:
                versions[key] = ""
            else:
                try:
                    versions[key] = current_evidence_version(
                        run,
                        cluster_attempt_id,
                        item["marker_attempt_id"],
                        item["cluster_id"],
                        tissue,
                    )
                except HTTPException:
                    versions[key] = ""
        marker = run.attempt("marker", item["marker_attempt_id"], cluster_attempt_id)
        if marker is not None and item["marker_attempt_id"] not in facts_cache:
            facts_cache[item["marker_attempt_id"]] = marker_review_facts(run, marker, root)
        facts = facts_cache.get(item["marker_attempt_id"])
        current_review = _review_id(marker, facts) if marker and facts else None
        reasons = []
        if facts is None or facts.result is None:
            reasons.append("marker 来源或产物已变化")
        if facts is not None and facts.blocked:
            reasons.append("有阶段正在运行，暂不可核对")
        elif current_review is None:
            reasons.append("当前没有有效的 marker 接受复核")
        elif current_review != item["marker_review_id"]:
            reasons.append("人工复核已被更新")
        if not tissue:
            reasons.append("研究背景缺少组织")
        elif versions.get(key, "") != item["evidence_version"]:
            reasons.append("候选证据已变化")
        result.append(
            {
                "annotation_id": item["annotation_id"],
                "cluster_id": item["cluster_id"],
                "kind": item["kind"],
                "label": item["label"],
                "reason": item["reason"],
                "created_at": item["created_at"],
                "marker_attempt_id": item["marker_attempt_id"],
                "marker_review_id": item["marker_review_id"],
                "evidence_version": item["evidence_version"],
                "current": not reasons,
                "invalidated_reason": "；".join(reasons) if reasons else None,
            }
        )
    return result
