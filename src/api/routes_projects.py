"""项目 CRUD：项目是扁平命名容器，会话可属于项目或未归类。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from src.api.auth import is_ephemeral_workspace
from src.api.deps import StoreDep
from src.api.errors import store_status
from src.api.research_context import ResearchContextInvalid, preview_response
from src.api.session_locks import lock_for
from src.research_context import FIELD_NAMES
from src.ui.record_files import writable_dir
from src.ui.store_errors import StoreError
from src.ui.usage import project_usage

router = APIRouter(prefix="/api", tags=["projects"])


class ProjectCreateRequest(BaseModel):
    """POST /api/projects 请求体；label 缺省时取工作目录名。"""

    label: str | None = None
    root_path: str | None = None


class ProjectUpdateRequest(BaseModel):
    label: str | None = None
    root_path: str | None = None
    archived: bool | None = None


class ProjectBackgroundRequest(BaseModel):
    """研究背景整体替换；五个字段都可为空。"""

    species: str | None = Field(default=None, max_length=2000)
    tissue: str | None = Field(default=None, max_length=2000)
    research_question: str | None = Field(default=None, max_length=2000)
    experimental_design: str | None = Field(default=None, max_length=2000)
    method_preferences: str | None = Field(default=None, max_length=2000)


class ResearchContextPreviewRequest(BaseModel):
    """预览本轮拟引用的字段；空列表表示不附加。"""

    fields: list[str] = Field(default_factory=list, max_length=5)


def _clean_background(body: ProjectBackgroundRequest) -> dict[str, str | None]:
    """去首尾空白、空串归一为 None，并拒绝无法编码的字符。"""
    cleaned: dict[str, str | None] = {}
    for name in FIELD_NAMES:
        value = (getattr(body, name) or "").strip()
        if not value:
            cleaned[name] = None
            continue
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise HTTPException(status_code=422, detail=f"{name} 包含非法字符") from exc
        cleaned[name] = value
    return cleaned


def _validated_root_path(value: str | None, repo_root: Path) -> str | None:
    """工作目录必须是绝对路径、已存在、是目录且可写；不自动创建或改动用户目录。"""
    if value is None or not value.strip():
        return None
    raw = Path(value.strip()).expanduser()
    if not raw.is_absolute():
        raise HTTPException(status_code=422, detail="工作目录必须是绝对路径")
    path = raw.resolve()
    if not path.is_dir():
        raise HTTPException(status_code=422, detail=f"工作目录不存在或不是目录：{path}")
    internal = [repo_root / name for name in ("data", ".wrroc", "snapshots", ".cellspatio")]
    if any(path == parent or path.is_relative_to(parent) for parent in internal):
        raise HTTPException(status_code=422, detail=f"工作目录不能位于应用数据目录内：{path}")
    if not writable_dir(path):
        raise HTTPException(status_code=422, detail=f"工作目录不可写：{path}")
    return str(path)


@router.get("/projects")
def list_projects(store: StoreDep, include_archived: bool = False) -> dict[str, Any]:
    """列出项目；默认隐藏已归档。"""
    return {"projects": store.list_projects(include_archived=include_archived)}


@router.post("/projects")
def create_project(body: ProjectCreateRequest, request: Request, store: StoreDep) -> dict[str, Any]:
    """新建项目；标签可省略，缺省取工作目录名。"""
    if is_ephemeral_workspace(request) and body.root_path:
        raise HTTPException(403, "访客不能指定服务器本地工作目录")
    label = (body.label or "").strip()
    root_path = _validated_root_path(body.root_path, request.app.state.repo_root)
    if not label:
        if root_path is None:
            raise HTTPException(status_code=422, detail="项目名不能为空")
        label = Path(root_path).name
        if not label:
            raise HTTPException(status_code=422, detail="无法从工作目录推导项目名，请填写项目名")
    project_id = store.create_project(label, root_path=root_path)
    return {"project": store.get_project(project_id)}


@router.get("/projects/{project_id}/usage")
def get_project_usage(project_id: str, request: Request, store: StoreDep) -> dict[str, Any]:
    """返回项目目录、会话产物与 kg_memory 的只读占用汇总。"""
    try:
        return project_usage(store, project_id, request.app.state.repo_root)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/background")
def get_project_background(project_id: str, store: StoreDep) -> dict[str, Any]:
    """读取研究背景；从未保存时版本 0、字段为空。"""
    try:
        return {"background": store.get_project_background(project_id)}
    except StoreError as exc:
        raise HTTPException(status_code=store_status(exc), detail=str(exc)) from exc


@router.put("/projects/{project_id}/background")
def save_project_background(
    project_id: str, body: ProjectBackgroundRequest, store: StoreDep
) -> dict[str, Any]:
    """整体保存五个字段，返回递增后的版本。"""
    try:
        background = store.save_project_background(project_id, _clean_background(body))
    except StoreError as exc:
        raise HTTPException(status_code=store_status(exc), detail=str(exc)) from exc
    return {"background": background}


@router.delete("/projects/{project_id}/background")
def clear_project_background(project_id: str, store: StoreDep) -> dict[str, Any]:
    """清空背景并递增版本；项目与会话不变。"""
    try:
        background = store.clear_project_background(project_id)
    except StoreError as exc:
        raise HTTPException(status_code=store_status(exc), detail=str(exc)) from exc
    return {"background": background}


@router.post("/projects/{project_id}/background/preview")
def preview_project_background(
    project_id: str,
    body: ResearchContextPreviewRequest,
    request: Request,
    store: StoreDep,
) -> dict[str, Any]:
    """只读预览：返回版本、实际附加文本与接收方模型。"""
    try:
        background = store.get_project_background(project_id)
    except StoreError as exc:
        raise HTTPException(status_code=store_status(exc), detail=str(exc)) from exc
    settings_store = getattr(request.app.state, "llm_settings_store", None)
    saved = settings_store.get() if settings_store else None
    agent = getattr(request.app.state, "agent", None)
    try:
        return preview_response(project_id, background, body.fields, saved, agent)
    except ResearchContextInvalid as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/projects/{project_id}")
def update_project(
    project_id: str, body: ProjectUpdateRequest, request: Request, store: StoreDep
) -> dict[str, Any]:
    """更新项目；归档前先拿项目下所有会话锁，运行中拒绝。"""
    if is_ephemeral_workspace(request) and "root_path" in body.model_fields_set:
        raise HTTPException(403, "访客不能指定服务器本地工作目录")
    if store.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    if body.label is not None and not body.label.strip():
        raise HTTPException(status_code=422, detail="项目名不能为空")
    root_path = (
        _validated_root_path(body.root_path, request.app.state.repo_root)
        if "root_path" in body.model_fields_set
        else None
    )
    locks = []
    if body.archived:
        sessions = [
            session
            for session in store.list_sessions(include_archived=False)
            if session["project_id"] == project_id
        ]
        for session in sessions:
            lock = lock_for(session["id"])
            if not lock.acquire(blocking=False):
                for held in locks:
                    held.release()
                raise HTTPException(status_code=409, detail="项目内有会话正在运行")
            locks.append(lock)
    try:
        store.update_project(
            project_id,
            label=body.label.strip() if body.label is not None else None,
            root_path=root_path,
            clear_root_path="root_path" in body.model_fields_set and root_path is None,
            archived=body.archived,
        )
    except StoreError as exc:
        raise HTTPException(status_code=store_status(exc), detail=str(exc)) from exc
    finally:
        for held in locks:
            held.release()
    return {"project": store.get_project(project_id)}
