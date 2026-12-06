"""项目运行只读投影：复用已记录的 run/attempt/review 事实，不执行阶段。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.analysis.evidence import identity
from src.analysis.review_facts import (
    ReviewFacts,
    cluster_review_facts,
    marker_review_facts,
    pca_dimension_facts,
    qc_review_facts,
)
from src.api.review_checklist import build_checklist
from src.api.routes_stages import summarize_stages
from src.api.stage_history import history_entry
from src.stage_defs import STAGE_LABELS
from src.ui.run_snapshot import RunSnapshot

SAFE_ARTIFACTS: dict[str, tuple[str, ...]] = {
    "qc": ("qc.png", "summary.json"),
    "filter": ("features.csv",),
    "pca": ("pca_diagnostics.png", "pca_stdev.csv"),
    "cluster": ("umap_clusters.png", "cluster_sizes.csv"),
    "marker": ("marker_dotplot.png", "cluster_marker_summary.csv", "markers.csv"),
}
ATTEMPT_STAGES = tuple(stage for stage, _ in STAGE_LABELS if stage not in ("qc", "dimensions"))

_MEDIA_TYPES = {
    ".png": "image/png",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
}


def _json_value(value: Any) -> Any:
    """阶段协议在库内是 JSON 字符串；坏数据原样返回，前端显示为缺失。"""
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def _last_time(run: RunSnapshot) -> str | None:
    """run 表没有创建时间，只能由预览/尝试/复核记录推导；全缺则 None。"""
    values: list[str] = []
    for preview in run.previews:
        for key in ("approved_at", "rejected_at"):
            if preview.get(key):
                values.append(str(preview[key]))
    for stage, _ in STAGE_LABELS:
        if stage in ("qc", "dimensions"):
            continue
        for attempt in run.stage_attempts(stage):
            for key in ("finished_at", "created_at"):
                if attempt.get(key):
                    values.append(str(attempt[key]))
    for review in run.dimension_reviews():
        if review.get("created_at"):
            values.append(str(review["created_at"]))
    for review in [*run.cluster_reviews(), *run.cluster_rejections()]:
        if review.get("created_at"):
            values.append(str(review["created_at"]))
    for review in run.marker_reviews():
        if review.get("created_at"):
            values.append(str(review["created_at"]))
    return max(values) if values else None


def _input_summary(run: RunSnapshot) -> dict[str, Any]:
    """只暴露可读输入摘要；不返回服务器绝对路径。"""
    evidence = run.get("evidence") or {}
    summary = evidence.get("summary") or {}
    input_path = evidence.get("input_path")
    files = []
    for item in evidence.get("inputs") or []:
        if not isinstance(item, dict) or not item.get("path"):
            continue
        files.append(
            {
                "name": Path(str(item["path"])).name,
                "bytes": item.get("bytes"),
                "sha256": item.get("sha256"),
            }
        )
    return {
        "name": Path(str(input_path)).name if input_path else None,
        "cells": summary.get("cells"),
        "features": summary.get("features"),
        "zero_count_cells": summary.get("zero_count_cells"),
        "warnings": summary.get("warnings") if isinstance(summary.get("warnings"), list) else [],
        "files": files,
    }


def run_summary(session: dict[str, Any], run: RunSnapshot) -> dict[str, Any]:
    """列表与详情共用的运行摘要；时间或输入缺失时保留 null。"""
    return {
        "project_id": session.get("project_id"),
        "session_id": session["id"],
        "session_title": session.get("title"),
        "session_archived_at": session.get("archived_at"),
        "run_id": run["run_id"],
        "revision": run["revision"],
        "last_activity_at": _last_time(run),
        "input": _input_summary(run),
        "stages": summarize_stages(run),
    }


def _fallback_facts(latest: dict[str, Any] | None, reason: str) -> ReviewFacts:
    """证据根不可用时保留历史记录，但不把任何记录当作当前事实。"""
    return ReviewFacts(
        result=None,
        latest=latest,
        current=None,
        invalidated_reason=reason,
        review_invalidated_reason="证据根不可用；该记录仅作历史",
        blocked=False,
    )


def _facts(
    run: RunSnapshot, root: Path | None
) -> tuple[
    ReviewFacts,
    dict[str, ReviewFacts],
    dict[str, ReviewFacts],
    dict[str, ReviewFacts],
]:
    """一次性重验各阶段事实；根不可读时统一降级为历史。"""
    if root is None:
        reason = "QC 目录不可读取，无法重验本 run 证据"
        previews = [p for p in run.previews if p["status"] in ("approved", "rejected")]
        pca = {}
        for attempt in run.stage_attempts("pca"):
            history = run.dimension_reviews(attempt["attempt_id"])
            pca[attempt["attempt_id"]] = _fallback_facts(history[-1] if history else None, reason)
        cluster = {}
        for attempt in run.stage_attempts("cluster"):
            decisions = [
                {**review, "outcome": "accepted"}
                for review in run.cluster_reviews(attempt["attempt_id"])
            ] + [
                {**review, "outcome": "rejected"}
                for review in run.cluster_rejections(attempt["attempt_id"])
            ]
            latest = max(decisions, key=lambda item: item["source_revision"], default=None)
            cluster[attempt["attempt_id"]] = _fallback_facts(latest, reason)
        marker = {}
        for attempt in run.stage_attempts("marker"):
            history = run.marker_reviews(attempt["attempt_id"])
            marker[attempt["attempt_id"]] = _fallback_facts(
                history[-1] if history else None, reason
            )
        return (
            _fallback_facts(previews[-1] if previews else None, reason),
            pca,
            cluster,
            marker,
        )

    qc = qc_review_facts(run, root)
    pca: dict[str, ReviewFacts] = {}
    cluster: dict[str, ReviewFacts] = {}
    marker: dict[str, ReviewFacts] = {}
    for attempt in run.stage_attempts("pca"):
        parent = run.attempt("filter", attempt["filter_attempt_id"])
        if parent is not None:
            pca[attempt["attempt_id"]] = pca_dimension_facts(run, parent, attempt, root)
    for attempt in run.stage_attempts("cluster"):
        cluster[attempt["attempt_id"]] = cluster_review_facts(run, attempt, root)
    for attempt in run.stage_attempts("marker"):
        marker[attempt["attempt_id"]] = marker_review_facts(run, attempt, root)
    return qc, pca, cluster, marker


def _review_status(facts: ReviewFacts | None, outcome: str | None) -> dict[str, Any] | None:
    """把可失效事实压成单一状态；不接受推断出的“当前”。"""
    if facts is None or facts.latest is None:
        return None
    current = facts.current is not None
    return {
        "status": outcome if current else "invalidated",
        "current": current,
        "reason": facts.latest.get("reason"),
        "reviewer": facts.latest.get("reviewer"),
        "created_at": facts.latest.get("created_at")
        or facts.latest.get("approved_at")
        or facts.latest.get("rejected_at"),
        "invalidated_reason": None if current else facts.review_invalidated_reason,
        "evidence_reason": facts.invalidated_reason,
    }


def _preview_status(facts: ReviewFacts, preview: dict[str, Any] | None) -> dict[str, Any] | None:
    """每个过滤尝试只看自己的预览，不把 run 级最新结论套到历史尝试上。"""
    if not preview or preview.get("status") not in ("approved", "rejected"):
        return None
    current = (facts.current or {}).get("preview_id") == preview.get("preview_id")
    return {
        "status": preview["status"] if current else "invalidated",
        "current": current,
        "reason": preview.get("reason"),
        "reviewer": preview.get("reviewer"),
        "created_at": preview.get("approved_at") or preview.get("rejected_at"),
        "invalidated_reason": None
        if current
        else (
            facts.review_invalidated_reason
            if (facts.latest or {}).get("preview_id") == preview.get("preview_id")
            else "已有更新的人工记录"
        ),
        "evidence_reason": facts.invalidated_reason,
    }


def _preview_reviews(facts: ReviewFacts, run: RunSnapshot) -> list[dict[str, Any]]:
    current_id = (facts.current or {}).get("preview_id")
    latest_id = (facts.latest or {}).get("preview_id")
    reviews = []
    for preview in run.previews:
        if preview.get("status") not in ("approved", "rejected"):
            continue
        current = preview.get("preview_id") == current_id
        reviews.append(
            {
                "review_id": preview.get("preview_id"),
                "outcome": preview.get("status"),
                "reason": preview.get("reason"),
                "reviewer": preview.get("reviewer"),
                "created_at": preview.get("approved_at") or preview.get("rejected_at"),
                "current": current,
                "invalidated_reason": None
                if current
                else (
                    facts.review_invalidated_reason
                    if preview.get("preview_id") == latest_id
                    else "已有更新的人工记录"
                ),
            }
        )
    return reviews


def _dimension_reviews(run: RunSnapshot, pca_facts: dict[str, ReviewFacts]) -> list[dict[str, Any]]:
    reviews = []
    for attempt in run.stage_attempts("pca"):
        facts = pca_facts.get(attempt["attempt_id"])
        if facts is None:
            continue
        current_id = (facts.current or {}).get("review_id")
        latest_id = (facts.latest or {}).get("review_id")
        for review in run.dimension_reviews(attempt["attempt_id"]):
            current = review.get("review_id") == current_id
            reviews.append(
                {
                    "review_id": review.get("review_id"),
                    "pca_attempt_id": attempt["attempt_id"],
                    "outcome": "accepted",
                    "dims": review.get("dims"),
                    "reason": review.get("reason"),
                    "created_at": review.get("created_at"),
                    "current": current,
                    "invalidated_reason": None
                    if current
                    else (
                        facts.review_invalidated_reason
                        if review.get("review_id") == latest_id
                        else "已有更新的人工记录"
                    ),
                }
            )
    return reviews


def _cluster_reviews(
    run: RunSnapshot, cluster_facts: dict[str, ReviewFacts]
) -> list[dict[str, Any]]:
    reviews = []
    for attempt in run.stage_attempts("cluster"):
        facts = cluster_facts.get(attempt["attempt_id"])
        if facts is None:
            continue
        current_id = (facts.current or {}).get("review_id")
        latest_id = (facts.latest or {}).get("review_id")
        decisions = [
            {**review, "outcome": "accepted"}
            for review in run.cluster_reviews(attempt["attempt_id"])
        ] + [
            {**review, "outcome": "rejected"}
            for review in run.cluster_rejections(attempt["attempt_id"])
        ]
        for review in sorted(decisions, key=lambda item: item.get("source_revision", 0)):
            current = review.get("review_id") == current_id
            reviews.append(
                {
                    "review_id": review.get("review_id"),
                    "cluster_attempt_id": attempt["attempt_id"],
                    "outcome": review["outcome"],
                    "reason": review.get("reason"),
                    "reviewer": review.get("reviewer"),
                    "created_at": review.get("created_at"),
                    "current": current,
                    "invalidated_reason": None
                    if current
                    else (
                        facts.review_invalidated_reason
                        if review.get("review_id") == latest_id
                        else "已有更新的人工记录"
                    ),
                }
            )
    return reviews


def _marker_reviews(run: RunSnapshot, marker_facts: dict[str, ReviewFacts]) -> list[dict[str, Any]]:
    reviews = []
    for attempt in run.stage_attempts("marker"):
        facts = marker_facts.get(attempt["attempt_id"])
        if facts is None:
            continue
        current_id = (facts.current or {}).get("review_id")
        latest_id = (facts.latest or {}).get("review_id")
        for review in run.marker_reviews(attempt["attempt_id"]):
            current = review.get("review_id") == current_id
            reviews.append(
                {
                    "review_id": review.get("review_id"),
                    "marker_attempt_id": attempt["attempt_id"],
                    "outcome": review.get("decision"),
                    "reason": review.get("reason"),
                    "reviewer": review.get("reviewer"),
                    "created_at": review.get("created_at"),
                    "current": current,
                    "invalidated_reason": None
                    if current
                    else (
                        facts.review_invalidated_reason
                        if review.get("review_id") == latest_id
                        else "已有更新的人工记录"
                    ),
                }
            )
    return reviews


def _missing(stage: str, attempt: dict[str, Any], parameters: Any, result: Any) -> list[str]:
    fields = []
    if not attempt.get("tool_version"):
        fields.append("tool_version")
    if stage in ATTEMPT_STAGES and not _has_value(parameters):
        fields.append("parameters")
    if attempt.get("status") in ("completed", "succeeded") and result is None:
        fields.append("result")
    return fields


def _has_value(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_has_value(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(_has_value(item) for item in value)
    return value not in (None, "")


def _attempts(
    stage: str,
    run: RunSnapshot,
    facts: ReviewFacts | dict[str, ReviewFacts],
) -> list[dict[str, Any]]:
    """按阶段展开全部尝试；统一去掉目录并显式列出缺失字段。"""
    entries = []
    if stage == "filter":
        qc_facts = (
            facts if isinstance(facts, ReviewFacts) else _fallback_facts(None, "缺少 QC 事实")
        )
        for attempt in run.stage_attempts("filter"):
            preview = next(
                (p for p in run.previews if p.get("preview_id") == attempt.get("preview_id")),
                None,
            )
            parameters = (preview or {}).get("params")
            item = history_entry("filter", attempt, result=attempt.get("result"))
            item.pop("directory", None)
            item["tool_version"] = attempt.get("tool_version")
            item["parameters"] = parameters
            item["missing"] = _missing(stage, attempt, parameters, attempt.get("result"))
            item["review"] = _preview_status(qc_facts, preview)
            entries.append(item)
        return entries

    stage_facts = facts if isinstance(facts, dict) else {}
    for attempt in run.stage_attempts(stage):
        fact = stage_facts.get(attempt["attempt_id"])
        result = fact.result if fact else None
        if result is None and (
            stage in ("filter", "pca") or attempt.get("status") in ("completed", "succeeded")
        ):
            result = attempt.get("result")
        parameters: dict[str, Any] = {
            "protocol": _json_value(attempt.get("protocol")),
            "reason": attempt.get("reason"),
        }
        if stage == "cluster":
            parameters["dims"] = (attempt.get("snapshot") or {}).get("review", {}).get("dims")
        item = history_entry(stage, attempt, result=result)
        item["tool_version"] = attempt.get("tool_version")
        item["parameters"] = parameters
        item["missing"] = _missing(stage, attempt, parameters, result)
        outcome = None
        if fact and fact.latest:
            if stage == "pca":
                outcome = "accepted"
            elif stage == "cluster":
                outcome = fact.latest.get("outcome")
            elif stage == "marker":
                outcome = fact.latest.get("decision")
        item["review"] = _review_status(fact, outcome)
        entries.append(item)
    return entries


def _artifact_kind(name: str) -> str:
    return {".png": "image", ".csv": "table", ".json": "record"}.get(Path(name).suffix, "record")


def _artifact_list(stage: str, registered: Any) -> list[dict[str, Any]]:
    entries = registered if isinstance(registered, dict) else {}
    artifacts = []
    for name in SAFE_ARTIFACTS.get(stage, ()):
        value = entries.get(name)
        present = isinstance(value, dict)
        artifacts.append(
            {
                "name": name,
                "kind": _artifact_kind(name),
                "bytes": value.get("bytes") if present else None,
                "sha256": value.get("sha256") if present else None,
                "registered": present,
            }
        )
    return artifacts


def _stage_artifacts(stage: str, run: RunSnapshot) -> list[dict[str, Any]]:
    if stage == "qc":
        return _artifact_list("qc", (run.get("evidence") or {}).get("artifacts"))
    if stage == "dimensions":
        return []
    artifacts = []
    for attempt in run.stage_attempts(stage):
        for artifact in _artifact_list(stage, (attempt.get("result") or {}).get("artifacts")):
            artifacts.append({**artifact, "attempt_id": attempt["attempt_id"]})
    return artifacts


def _latest_stage_review(
    stage: str, attempts: list[dict[str, Any]], facts: dict[str, ReviewFacts]
) -> dict[str, Any] | None:
    """阶段级复核只取最近一次尝试的当前事实；历史尝试各有自己的复核条目。"""
    if not attempts:
        return None
    attempt = attempts[-1]
    fact = facts.get(attempt["attempt_id"])
    outcome = None
    if fact and fact.latest:
        if stage == "pca":
            outcome = "accepted"
        elif stage == "cluster":
            outcome = fact.latest.get("outcome")
        elif stage == "marker":
            outcome = fact.latest.get("decision")
    return _review_status(fact, outcome)


def _dimension_stage_review(reviews: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not reviews:
        return None
    latest = reviews[-1]
    return {
        "status": "accepted" if latest["current"] else "invalidated",
        "current": latest["current"],
        "reason": latest.get("reason"),
        "reviewer": None,
        "created_at": latest.get("created_at"),
        "invalidated_reason": latest.get("invalidated_reason"),
        "evidence_reason": None,
    }


def _stage_row(
    stage: str,
    label: str,
    status: dict[str, Any],
    attempts: list[dict[str, Any]],
    review: dict[str, Any] | None,
    reviews: list[dict[str, Any]],
    artifacts: list[dict[str, Any]],
) -> dict[str, Any]:
    """单阶段只读行；执行状态与人工复核分开，缺失保持 null。"""
    return {
        "id": stage,
        "label": label,
        "status": status.get("status"),
        "updated_at": status.get("updated_at"),
        "execution_status": attempts[-1].get("status") if attempts else None,
        "review": review,
        "attempts": attempts,
        "reviews": reviews,
        "artifacts": artifacts,
    }


def run_detail(
    project: dict[str, Any],
    session: dict[str, Any],
    run: RunSnapshot,
    root: Path | None,
    blocked: str | None = None,
    background: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """返回只读详情；所有写入路径都不在这里出现。"""
    qc_facts, pca_facts, cluster_facts, marker_facts = _facts(run, root)
    statuses = {stage["id"]: stage for stage in summarize_stages(run)}
    dimensions = _dimension_reviews(run, pca_facts)
    clusters = _cluster_reviews(run, cluster_facts)
    markers = _marker_reviews(run, marker_facts)
    stage_rows = []
    for stage, label in STAGE_LABELS:
        if stage == "qc":
            attempts = []
            reviews = _preview_reviews(qc_facts, run)
            review = _review_status(
                qc_facts, (qc_facts.latest or {}).get("status") if qc_facts.latest else None
            )
        elif stage == "filter":
            attempts = _attempts("filter", run, qc_facts)
            reviews = _preview_reviews(qc_facts, run)
            review = _review_status(
                qc_facts, (qc_facts.latest or {}).get("status") if qc_facts.latest else None
            )
        elif stage == "pca":
            attempts = _attempts("pca", run, pca_facts)
            reviews = []
            review = _latest_stage_review("pca", run.stage_attempts("pca"), pca_facts)
        elif stage == "dimensions":
            attempts = []
            reviews = dimensions
            review = _dimension_stage_review(dimensions)
        elif stage == "cluster":
            attempts = _attempts("cluster", run, cluster_facts)
            reviews = clusters
            review = _latest_stage_review("cluster", run.stage_attempts("cluster"), cluster_facts)
        else:
            attempts = _attempts("marker", run, marker_facts)
            reviews = markers
            review = _latest_stage_review("marker", run.stage_attempts("marker"), marker_facts)
        stage_rows.append(
            _stage_row(
                stage,
                label,
                statuses[stage],
                attempts,
                review,
                reviews,
                _stage_artifacts(stage, run),
            )
        )
    return {
        "project": {
            "id": project["id"],
            "label": project["label"],
            "archived_at": project.get("archived_at"),
        },
        "session": {
            "id": session["id"],
            "title": session.get("title"),
            "archived_at": session.get("archived_at"),
        },
        "run": run_summary(session, run),
        "checklist": build_checklist(
            run,
            qc_facts,
            pca_facts,
            cluster_facts,
            marker_facts,
            _input_summary(run),
            background,
        ),
        "stages": stage_rows,
        "blocked": [blocked] if blocked else [],
        "readonly": True,
    }


def _registered(
    run: RunSnapshot, stage: str, attempt_id: str, name: str
) -> tuple[Path, dict[str, Any]]:
    if name not in SAFE_ARTIFACTS.get(stage, ()):
        raise ValueError("产物不在可打开的只读清单")
    if stage == "qc":
        if attempt_id != "qc":
            raise ValueError("QC 产物身份不存在")
        registered = ((run.get("evidence") or {}).get("artifacts") or {}).get(name)
        directory = Path(run["directory"])
    else:
        attempt = run.attempt(stage, attempt_id)
        if attempt is None:
            raise ValueError("阶段尝试不存在")
        registered = ((attempt.get("result") or {}).get("artifacts") or {}).get(name)
        directory = Path(attempt["directory"])
    if not isinstance(registered, dict):
        raise ValueError("产物未登记")
    return directory.resolve(), registered


def read_artifact(run: RunSnapshot, stage: str, attempt_id: str, name: str) -> tuple[bytes, str]:
    """读取登记产物并核对实际字节；不修复、不重建。"""
    directory, registered = _registered(run, stage, attempt_id, name)
    if not directory.is_dir():
        raise ValueError("产物目录缺失")
    path = directory / name
    if path.resolve().parent != directory or not path.is_file():
        raise ValueError("产物缺失或路径非法")
    data = path.read_bytes()
    actual = identity(data)
    if any(registered.get(key) != value for key, value in actual.items()):
        raise ValueError("产物内容已变化，不能用于复核")
    media_type = _MEDIA_TYPES.get(Path(name).suffix, "application/octet-stream")
    return data, media_type
