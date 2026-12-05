"""跨阶段路由共用的只读定位；路径与父链不能来自客户端。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import HTTPException

from src.stage_defs import CLUSTER, PCA
from src.ui.analysis_roots import AnalysisRoots
from src.ui.run_snapshot import RunSnapshot
from src.ui.session_store import SessionStore


def run_qc_root(roots: AnalysisRoots, run: RunSnapshot) -> Path:
    """由应用注入的 roots 校验并返回 run 的 QC 根。"""
    return roots.qc_root(run)


def require_run(store: SessionStore, session_id: str, run_id: str) -> RunSnapshot:
    """关联缺失/跨会话统一 404，不扫描旧消息路径。"""
    run = store.get_qc_run(session_id, run_id)
    if run is None:
        raise HTTPException(404, "QC 关联不存在；旧证据需重新 QC 才能交互")
    return run


def require_parent(run: RunSnapshot, filter_attempt_id: str) -> dict[str, Any]:
    """仅定位已关联父记录。"""
    parent = run.attempt("filter", filter_attempt_id)
    if parent is None:
        raise HTTPException(404, "父过滤关联不存在")
    return parent


def require_pca(run: RunSnapshot, filter_attempt_id: str, attempt_id: str) -> dict[str, Any]:
    """只定位本会话关联的 PCA。"""
    attempt = run.attempt("pca", attempt_id, filter_attempt_id)
    if attempt is None:
        raise HTTPException(404, "PCA 关联不存在")
    return attempt


def require_cluster(run: RunSnapshot, pca_attempt_id: str, attempt_id: str) -> dict[str, Any]:
    """只定位本 run 与 PCA 下的确切聚类尝试。"""
    cluster = run.attempt("cluster", attempt_id, pca_attempt_id)
    if cluster is None:
        raise HTTPException(404, "聚类关联不存在")
    return cluster


def require_marker(run: RunSnapshot, cluster_attempt_id: str, attempt_id: str) -> dict[str, Any]:
    """只定位本聚类尝试下的确切 marker 尝试。"""
    marker = run.attempt("marker", attempt_id, cluster_attempt_id)
    if marker is None:
        raise HTTPException(404, "marker 关联不存在")
    return marker


def require_stage(run: RunSnapshot, stage: str, attempt_id: str, missing: str) -> dict[str, Any]:
    """只按自身身份定位；父链由调用方继续用 require_parent/require_pca 核对。"""
    attempt = run.attempt(stage, attempt_id)
    if attempt is None:
        raise HTTPException(404, missing)
    return attempt


def require_cluster_chain(
    run: RunSnapshot, attempt_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """按聚类尝试反查 PCA 与过滤父链，返回本 run 的确切聚类记录与其 PCA。"""
    attempt = require_stage(run, CLUSTER.name, attempt_id, "聚类关联不存在")
    pca = require_stage(run, PCA.name, attempt["pca_attempt_id"], "PCA 关联不存在")
    parent = require_parent(run, pca["filter_attempt_id"])
    pca = require_pca(run, parent["attempt_id"], pca["attempt_id"])
    return require_cluster(run, pca["attempt_id"], attempt_id), pca
