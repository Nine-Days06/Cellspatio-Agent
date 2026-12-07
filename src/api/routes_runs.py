"""项目运行只读入口：列表、详情与已登记产物，不触发任何阶段。"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from src.analysis.review_facts import marker_review_facts
from src.analysis.sc_cluster import checked_completed_cluster
from src.analysis.sc_pca import DIMENSION_RECORD_VERSION
from src.api.cluster_annotations import annotate, history
from src.api.cluster_candidates import candidate_bundle, marker_rows, payload, top_markers
from src.api.deps import StoreDep
from src.api.errors import EVIDENCE_ERRORS
from src.api.project_runs import SAFE_ARTIFACTS, read_artifact, run_detail, run_summary
from src.api.selected_cluster import ClusterContextError, cluster_receiver, prepare
from src.api.stage_lookup import (
    require_cluster_chain,
    require_marker,
    run_qc_root,
)
from src.api.verified_artifact import verified_rows
from src.ui.run_snapshot import RunSnapshot


class AnnotationRequest(BaseModel):
    """暂定选择或未知；理由必填，候选证据版本用于拒绝过期写入。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    cluster_attempt_id: str = Field(min_length=1, max_length=64)
    marker_attempt_id: str = Field(min_length=1, max_length=64)
    marker_review_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    cluster_id: str = Field(min_length=1, max_length=32)
    kind: Literal["label", "unknown"]
    label: str = Field(default="", max_length=200)
    reason: str = Field(min_length=1, max_length=2000)
    evidence_version: str = Field(pattern=r"^[0-9a-f]{64}$")
    revision: int = Field(strict=True, ge=0, le=2**63 - 1)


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
    background = store.get_project_background(project_id)
    return run_detail(project, session, run, root, blocked=blocked, background=background)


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
    attempt, pca = require_cluster_chain(run, attempt_id)
    pca_attempt_id = pca["attempt_id"]
    filter_attempt_id = pca["filter_attempt_id"]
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
            coords = verified_rows(attempt, "umap_embeddings.csv")
            labels = verified_rows(attempt, "clusters.csv")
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


@router.get("/runs/{session_id}/{run_id}/clusters/{attempt_id}/candidates")
def get_cluster_candidates(
    project_id: str,
    session_id: str,
    run_id: str,
    attempt_id: str,
    request: Request,
    response: Response,
    store: StoreDep,
    marker_attempt_id: str = Query(..., max_length=64),
    cluster_id: str = Query(..., max_length=32),
) -> dict[str, Any]:
    """单簇候选：只用本地结构化标志物条目与只读文献检索，不触发任何阶段。"""
    try:
        _project(store, project_id)
        _, run = _run(store, project_id, session_id, run_id)
    except sqlite3.Error as exc:
        logger.error("cluster candidates read failed: %s", type(exc).__name__)
        raise HTTPException(409, "聚类状态读取失败，请检查本地数据库") from exc
    attempt, _ = require_cluster_chain(run, attempt_id)
    marker = require_marker(run, attempt_id, marker_attempt_id)
    response.headers["Cache-Control"] = "no-store"

    def blocked(reason: str) -> dict[str, Any]:
        return payload(
            run,
            attempt,
            marker,
            cluster_id,
            blocked=[reason],
            review=None,
            markers=[],
            candidates=[],
            notes=[],
            evidence_version="",
            unknown=True,
        )

    if attempt["status"] != "completed":
        return blocked("聚类尝试未完成；不能生成候选")
    if marker["status"] != "completed":
        return blocked("marker 尝试未完成；不能生成候选")
    root, root_error = _root(request, run)
    if root is None:
        raise HTTPException(409, root_error or "QC 目录不可读取")
    try:
        checked_completed_cluster(run, attempt, root, DIMENSION_RECORD_VERSION)
    except EVIDENCE_ERRORS as exc:
        raise HTTPException(409, "聚类来源或本地产物已变化，不能生成候选（绑定已失效）") from exc
    facts = marker_review_facts(run, marker, root)
    if facts.blocked:
        return blocked("有阶段正在运行；候选暂不可用，请等待完成")
    if facts.current is None:
        return blocked(facts.review_invalidated_reason or "该 marker 尝试没有当前有效的人工复核")
    if facts.current.get("decision") != "accepted":
        return blocked("当前 marker 复核为拒绝；不能据此生成细胞类型候选")

    background = store.get_project_background(project_id) or {}
    tissue = str(background.get("tissue") or "").strip()
    if not tissue:
        return blocked("研究背景缺少组织；无法判断标志物条目的适用性，请先在项目设置中补充")
    try:
        markers = top_markers(marker, cluster_id)
    except EVIDENCE_ERRORS as exc:
        raise HTTPException(409, "marker 产物与登记身份不符，不能生成候选") from exc
    if not markers:
        return payload(
            run,
            attempt,
            marker,
            cluster_id,
            blocked=[],
            review={
                "review_id": facts.current.get("review_id"),
                "decision": facts.current.get("decision"),
                "reason": facts.current.get("reason"),
                "created_at": facts.current.get("created_at"),
            },
            markers=[],
            candidates=[],
            notes=["该簇没有可用的 marker 记录；候选未知"],
            evidence_version="",
            unknown=True,
        )

    bundle = candidate_bundle(
        marker_rows(),
        [item["symbol"] for item in markers],
        tissue,
        getattr(request.app.state, "knowledge_backend", None),
    )
    return payload(
        run,
        attempt,
        marker,
        cluster_id,
        blocked=[],
        review={
            "review_id": facts.current.get("review_id"),
            "decision": facts.current.get("decision"),
            "reason": facts.current.get("reason"),
            "created_at": facts.current.get("created_at"),
        },
        markers=markers,
        candidates=bundle["candidates"],
        notes=bundle["notes"],
        evidence_version=bundle["evidence_version"],
        unknown=bundle["unknown"],
    )


@router.get("/runs/{session_id}/{run_id}/clusters/{attempt_id}/summary")
def get_cluster_summary(
    project_id: str,
    session_id: str,
    run_id: str,
    attempt_id: str,
    request: Request,
    response: Response,
    store: StoreDep,
    marker_attempt_id: str = Query(..., max_length=64),
    cluster_id: str = Query(..., max_length=32),
) -> dict[str, Any]:
    """单簇资料预览：只回身份、摘要、版本与接收方，供一次性方法讨论引用。"""
    _project(store, project_id)
    session, run = _run(store, project_id, session_id, run_id)
    if session.get("archived_at"):
        raise HTTPException(409, "会话已归档，不能预览单簇资料")
    attempt, _ = require_cluster_chain(run, attempt_id)
    marker = require_marker(run, attempt_id, marker_attempt_id)
    response.headers["Cache-Control"] = "no-store"
    root, root_error = _root(request, run)
    if root is None:
        raise HTTPException(409, root_error or "QC 目录不可读取，请重新预览单簇资料")
    settings_store = getattr(request.app.state, "llm_settings_store", None)
    saved = settings_store.get() if settings_store else None
    agent = getattr(request.app.state, "agent", None)
    runtime = getattr(agent, "agent_runtime", None)
    client = getattr(runtime, "llm_client", None)
    model = getattr(runtime, "model", "") or getattr(agent, "llm_model", "") or ""
    try:
        return prepare(
            project_id=project_id,
            session_id=session["id"],
            run=run,
            cluster=attempt,
            marker=marker,
            cluster_id=cluster_id,
            root=root,
            recipient=cluster_receiver(saved, client, model),
        )
    except ClusterContextError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/runs/{session_id}/{run_id}/clusters/{attempt_id}/annotations")
def get_annotations(
    project_id: str,
    session_id: str,
    run_id: str,
    attempt_id: str,
    request: Request,
    store: StoreDep,
    cluster_id: str | None = Query(None, max_length=32),
) -> dict[str, Any]:
    """该聚类尝试（可限定簇）的全部暂定记录；只有来源一致才标当前。"""
    _project(store, project_id)
    _, run = _run(store, project_id, session_id, run_id)
    require_cluster_chain(run, attempt_id)
    root, _ = _root(request, run)
    if root is None:
        raise HTTPException(409, "QC 目录不可读取，无法核对记录来源")
    return {
        "run_id": run["run_id"],
        "cluster_attempt_id": attempt_id,
        "annotations": history(
            store,
            run,
            project_id,
            cluster_attempt_id=attempt_id,
            cluster_id=cluster_id,
            root=root,
        ),
    }


@router.post("/runs/{session_id}/{run_id}/clusters/{attempt_id}/annotations")
def post_annotation(
    project_id: str,
    session_id: str,
    run_id: str,
    attempt_id: str,
    body: AnnotationRequest,
    request: Request,
    store: StoreDep,
) -> dict[str, Any]:
    """写入前重验当前复核与候选证据；不改产物、复核或阶段状态。"""
    _project(store, project_id)
    _, run = _run(store, project_id, session_id, run_id)
    if body.cluster_attempt_id != attempt_id:
        raise HTTPException(409, "聚类尝试与请求路径不一致")
    require_cluster_chain(run, attempt_id)
    root, _ = _root(request, run)
    if root is None:
        raise HTTPException(409, "QC 目录不可读取，无法核对记录来源")
    saved = annotate(
        store,
        run,
        project_id,
        cluster_attempt_id=attempt_id,
        marker_attempt_id=body.marker_attempt_id,
        marker_review_id=body.marker_review_id,
        cluster_id=body.cluster_id,
        kind=body.kind,
        label=body.label,
        reason=body.reason,
        evidence_version=body.evidence_version,
        revision=body.revision,
        root=root,
    )
    return {"annotation": saved}
