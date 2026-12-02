"""会话阶段摘要：只读聚合已有记录，供工作台阶段脊柱消费。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from src.api.deps import StoreDep
from src.ui.run_snapshot import RunSnapshot

router = APIRouter(prefix="/api/sessions/{session_id}", tags=["stages"])

_STAGES = (
    ("qc", "QC"),
    ("filter", "过滤"),
    ("pca", "PCA"),
    ("dimensions", "维度选择"),
    ("cluster", "聚类"),
    ("marker", "Markers"),
)


def _timestamp(item: dict[str, Any] | None) -> str | None:
    """按完成时间优先返回可展示时间；缺失时返回 None，不伪造。"""
    if not item:
        return None
    for key in ("finished_at", "approved_at", "reviewed_at", "started_at", "created_at"):
        value = item.get(key)
        if value:
            return str(value)
    return None


def _attempt_status(attempt: dict[str, Any] | None, reviewed: bool) -> str:
    """运行/失败优先；完成但未复核显示 review。"""
    if attempt is None:
        return "pending"
    status = attempt.get("status")
    if status == "running":
        return "running"
    if status == "failed":
        return "failed"
    return "done" if reviewed else "review"


def summarize_stages(run: RunSnapshot | None) -> list[dict[str, Any]]:
    """把单个 QC run 的尝试与复核记录投影为六个阶段状态。"""
    if run is None:
        return [
            {"id": stage, "label": label, "status": "unknown", "updated_at": None}
            for stage, label in _STAGES
        ]

    filter_attempts = run.stage_attempts("filter")
    pca_attempts = run.stage_attempts("pca")
    cluster_attempts = run.stage_attempts("cluster")
    marker_attempts = run.stage_attempts("marker")

    filter_done = any(preview.get("status") == "approved" for preview in run.previews)
    dimensions_done = bool(run.dimension_reviews())
    cluster_done = any(review.get("accepted") for review in run.cluster_reviews())
    marker_done = any(review.get("decision") == "accepted" for review in run.marker_reviews())
    pca_latest = pca_attempts[-1] if pca_attempts else None
    pca_status = _attempt_status(pca_latest, dimensions_done)

    entries = {
        "qc": {"status": "done", "updated_at": _timestamp(dict(run))},
        "filter": {
            "status": _attempt_status(
                filter_attempts[-1] if filter_attempts else None, filter_done
            ),
            "updated_at": _timestamp(filter_attempts[-1] if filter_attempts else None),
        },
        "pca": {
            "status": pca_status,
            "updated_at": _timestamp(pca_latest),
        },
        "dimensions": {
            "status": "done"
            if dimensions_done
            else (
                "blocked"
                if pca_status in {"failed", "running"}
                else "review"
                if pca_latest
                else "pending"
            ),
            "updated_at": _timestamp(run.dimension_reviews()[-1] if dimensions_done else None),
        },
        "cluster": {
            "status": _attempt_status(
                cluster_attempts[-1] if cluster_attempts else None, cluster_done
            ),
            "updated_at": _timestamp(cluster_attempts[-1] if cluster_attempts else None),
        },
        "marker": {
            "status": _attempt_status(
                marker_attempts[-1] if marker_attempts else None, marker_done
            ),
            "updated_at": _timestamp(marker_attempts[-1] if marker_attempts else None),
        },
    }

    previous_done = True
    stages: list[dict[str, Any]] = []
    for stage, label in _STAGES:
        entry = entries[stage]
        status = entry["status"]
        if status == "pending" and not previous_done:
            status = "blocked"
        previous_done = status == "done"
        stages.append(
            {
                "id": stage,
                "label": label,
                "status": status,
                "updated_at": entry["updated_at"],
            }
        )
    return stages


@router.get("/stages")
def get_stages(session_id: str, store: StoreDep) -> dict[str, Any]:
    """读取会话最近一次受控 run 的阶段状态；不触发运行或写库。"""
    if store.get_session(session_id) is None:
        raise HTTPException(404, "会话不存在")
    runs = store.list_qc_runs(session_id)
    if not runs:
        run_id, run = None, None
    else:
        run_id = runs[-1]["run_id"]
        run = store.get_qc_run(session_id, run_id)
    return {"run_id": run_id, "stages": summarize_stages(run)}
