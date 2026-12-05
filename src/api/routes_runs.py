"""项目运行只读入口：列表、详情与已登记产物，不触发任何阶段。"""

from __future__ import annotations

import csv
import io
import logging
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from src.analysis.sc_cluster import checked_completed_cluster
from src.analysis.sc_pca import DIMENSION_RECORD_VERSION
from src.api.deps import StoreDep
from src.api.errors import EVIDENCE_ERRORS
from src.api.project_runs import SAFE_ARTIFACTS, read_artifact, run_detail, run_summary
from src.api.stage_lookup import (
    require_cluster,
    require_parent,
    require_pca,
    require_stage,
    run_qc_root,
)
from src.api.verified_artifact import read_verified_artifact
from src.stage_defs import CLUSTER, PCA
from src.ui.run_snapshot import RunSnapshot

router = APIRouter(prefix="/api/projects/{project_id}", tags=["project-runs"])
logger = logging.getLogger(__name__)


def _project(store: StoreDep, project_id: str) -> dict[str, Any]:
    project = store.get_project(project_id)
    if project is None:
        raise HTTPException(404, "项目不存在")
    return project


def _run(
    store: StoreDep, project_id: str, session_id: str, run_id: str
) -> tuple[dict[str, Any], RunSnapshot]:
    session = store.get_session(session_id)
    if session is None or session.get("project_id") != project_id:
        raise HTTPException(404, "运行不属于该项目")
    run = store.get_qc_run(session_id, run_id)
    if run is None:
        raise HTTPException(404, "运行不存在")
    return session, run


def _root(request: Request, run: RunSnapshot) -> tuple[Path | None, str | None]:
    try:
        return run_qc_root(request.app.state.analysis_roots, run), None
    except (ValueError, OSError):
        return None, "QC 目录不可读取，详情只显示数据库记录"


@router.get("/runs")
def list_runs(project_id: str, store: StoreDep) -> dict[str, Any]:
    """项目下全部会话运行（含归档会话），不执行 R 或审批。"""
    project = _project(store, project_id)
    runs = []
    for row in store.list_project_runs(project_id):
        run = store.get_qc_run(row["session_id"], row["run_id"])
        if run is None:
            continue
        session = {
            "id": row["session_id"],
            "title": row["session_title"],
            "project_id": row["project_id"],
            "archived_at": row["session_archived_at"],
        }
        runs.append(run_summary(session, run))
    runs.sort(key=lambda item: item["last_activity_at"] or "", reverse=True)
    return {
        "project": {
            "id": project["id"],
            "label": project["label"],
            "archived_at": project.get("archived_at"),
        },
        "runs": runs,
    }


@router.get("/runs/{session_id}/{run_id}")
def get_run(
    project_id: str, session_id: str, run_id: str, request: Request, store: StoreDep
) -> dict[str, Any]:
    """只读详情：阶段状态、全部尝试、复核历史与登记产物。"""
    project = _project(store, project_id)
    session, run = _run(store, project_id, session_id, run_id)
    root, blocked = _root(request, run)
    return run_detail(project, session, run, root, blocked=blocked)


@router.get("/runs/{session_id}/{run_id}/artifacts/{stage}/{attempt_id}/{name}")
def get_artifact(
    project_id: str,
    session_id: str,
    run_id: str,
    stage: str,
    attempt_id: str,
    name: str,
    request: Request,
    store: StoreDep,
) -> Response:
    """只在登记身份与当前字节相符时返回产物；不改写、不重生成。"""
    _project(store, project_id)
    _, run = _run(store, project_id, session_id, run_id)
    root, blocked = _root(request, run)
    if root is None:
        raise HTTPException(409, blocked or "QC 目录不可读取")
    if stage not in SAFE_ARTIFACTS or name not in SAFE_ARTIFACTS[stage]:
        raise HTTPException(404, "产物不在只读清单")
    if stage == "qc" and attempt_id != "qc":
        raise HTTPException(404, "QC 产物身份不存在")
    if stage != "qc" and run.attempt(stage, attempt_id) is None:
        raise HTTPException(404, "阶段尝试不存在")
    try:
        data, media_type = read_artifact(run, stage, attempt_id, name)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(
        data,
        media_type=media_type,
        headers={"Cache-Control": "no-store"},
    )


def _verified_rows(attempt: dict[str, Any], name: str) -> list[dict[str, str]]:
    """登记身份核对通过后才解析 CSV；不落盘、不回传逐细胞标识。"""
    artifact = read_verified_artifact(attempt=attempt, name=name, identity_error=f"{name} 身份变化")
    return list(csv.DictReader(io.StringIO(artifact.data.decode("utf-8-sig"))))


@router.get("/runs/{session_id}/{run_id}/clusters/{attempt_id}/umap")
def get_run_umap(
    project_id: str,
    session_id: str,
    run_id: str,
    attempt_id: str,
    request: Request,
    response: Response,
    store: StoreDep,
) -> dict[str, Any]:
    """交互式 UMAP：只回坐标、簇标签与簇大小，逐细胞 barcode 不出后端。"""
    try:
        _project(store, project_id)
        _, run = _run(store, project_id, session_id, run_id)
    except sqlite3.Error as exc:
        logger.error("run umap read failed: %s", type(exc).__name__)
        raise HTTPException(409, "聚类状态读取失败，请检查本地数据库") from exc
    attempt = require_stage(run, CLUSTER.name, attempt_id, "聚类关联不存在")
    pca_attempt_id = attempt["pca_attempt_id"]
    pca = require_stage(run, PCA.name, pca_attempt_id, "PCA 关联不存在")
    filter_attempt_id = require_parent(run, pca["filter_attempt_id"])["attempt_id"]
    require_pca(run, filter_attempt_id, pca_attempt_id)
    attempt = require_cluster(run, pca_attempt_id, attempt_id)
    root, blocked = _root(request, run)
    points: list[dict[str, Any]] | None = None
    sizes: list[dict[str, Any]] | None = None
    cells = clusters = None
    messages: list[str] = []
    if attempt["status"] != "completed":
        messages.append("聚类尝试未完成；不会显示交互式坐标")
    elif root is None:
        raise HTTPException(409, blocked or "QC 目录不可读取")
    else:
        try:
            summary = checked_completed_cluster(run, attempt, root, DIMENSION_RECORD_VERSION)
        except EVIDENCE_ERRORS as exc:
            raise HTTPException(
                409, "聚类来源、协议或本地产物已变化，坐标不能用于复核（绑定已失效）"
            ) from exc
        try:
            coords = _verified_rows(attempt, "umap_embeddings.csv")
            labels = _verified_rows(attempt, "clusters.csv")
        except EVIDENCE_ERRORS as exc:
            raise HTTPException(
                409, "UMAP 坐标或聚类标签与登记身份不符，不能用于复核（成员或产物不一致）"
            ) from exc
        try:
            points = [
                {
                    "x": float(point["UMAP_1"]),
                    "y": float(point["UMAP_2"]),
                    "cluster_id": label["cluster_id"],
                }
                for point, label in zip(coords, labels, strict=True)
            ]
        except ValueError as exc:
            raise HTTPException(409, "UMAP 坐标与聚类标签的成员不一致，不能用于复核") from exc
        try:
            sizes = [
                {
                    "cluster_id": row["cluster_id"],
                    "cells": row["cells"],
                    "proportion": row["proportion"],
                }
                for row in summary["cluster_sizes"]
            ]
            cells = summary["cells"]
            clusters = summary["clusters"]
        except EVIDENCE_ERRORS as exc:
            raise HTTPException(409, "聚类汇总与坐标不一致，不能用于复核") from exc
    response.headers["Cache-Control"] = "no-store"
    return {
        "run_id": run["run_id"],
        "attempt_id": attempt["attempt_id"],
        "pca_attempt_id": pca_attempt_id,
        "filter_attempt_id": filter_attempt_id,
        "status": attempt["status"],
        "blocked": messages,
        "cells": cells,
        "clusters": clusters,
        "points": points,
        "cluster_sizes": sizes,
    }
