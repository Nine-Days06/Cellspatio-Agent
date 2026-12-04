"""项目运行只读入口：列表、详情与已登记产物，不触发任何阶段。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from src.api.deps import StoreDep
from src.api.project_runs import SAFE_ARTIFACTS, read_artifact, run_detail, run_summary
from src.api.stage_lookup import run_qc_root
from src.ui.run_snapshot import RunSnapshot

router = APIRouter(prefix="/api/projects/{project_id}", tags=["project-runs"])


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
