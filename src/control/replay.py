"""复现历史运行：旧快照兼容、打包配方组装与显式重跑。"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Any

from src.config import is_local_mode
from src.control.provenance import (
    project_root,
    read_build_info,
    script_for_run,
    successful_step_script,
)
from src.control.replay_workspace import ReplayWorkspace
from src.control.snapshot_manager import SnapshotArchiveMismatch, SnapshotManager
from src.control.wrroc_store import WRROCStore

logger = logging.getLogger(__name__)


def _load_run(repo_root: Path, run_id: str) -> Any:
    """读取 WRROC 运行记录；不存在返回 None。"""
    return WRROCStore(repo_root / ".wrroc").load(run_id)


def _run_script(run: Any) -> str | None:
    """与溯源共用成功步骤脚本选择，并保留旧记录回查顺序。"""
    return script_for_run(run)


def _analysis_root(repo_root: Path, run: Any) -> Path:
    """解析会话分析根；优先使用已有会话数据库，否则回退数据根。"""
    context = getattr(getattr(run, "input", None), "context", None) or {}
    session_id = context.get("session_id")
    db_path = repo_root / ".cellspatio" / "sessions.db"
    data_root = Path.cwd() if is_local_mode() else repo_root / "data"
    if session_id and db_path.is_file():
        try:
            from src.ui.analysis_roots import AnalysisRoots
            from src.ui.session_store import SessionStore

            roots = AnalysisRoots(
                SessionStore(db_path),
                repo_root,
                data_root=data_root,
                single_user=is_local_mode(),
            )
            return roots.for_session(session_id)
        except (OSError, ValueError, KeyError) as exc:
            logger.warning("无法解析会话分析根，回退 data/analysis: %s", exc)
    return (data_root / "analysis").resolve()


def _sync_environment(path: Path) -> None:
    """旧快照/Git 模式保留环境同步；打包模式不调用。"""
    if (path / "pyproject.toml").exists() or (path / "uv.lock").exists():
        if shutil.which("uv"):
            subprocess.run(["uv", "sync"], cwd=path, check=False, capture_output=True)
    if (path / "renv.lock").exists() and shutil.which("R"):
        subprocess.run(["R", "-e", "renv::restore()"], cwd=path, check=False, capture_output=True)


def _build_warnings(provenance: dict[str, Any]) -> list[str]:
    """构建标识不一致时提示，但不阻止复现。"""
    current = read_build_info()
    recorded = provenance.get("app_build")
    if current and recorded and current.get("app_build") != recorded:
        return [f"app_build_mismatch: 记录为 {recorded}，当前为 {current.get('app_build')}"]
    return []


def _bundled_r_home() -> Path | None:
    """打包客户端内置 R 的位置；源码仓库也允许 runtime/R。"""
    root = project_root()
    names = ("Rscript.exe", "Rscript")
    for base in (root / "runtime" / "R", root.parent / "runtime" / "R"):
        if any((base / "bin" / name).is_file() for name in names):
            return base
    return None


def _restored_snapshot(run_id: str, snapshot: Path) -> dict[str, Any]:
    """保留既有普通目录与 worktree 的同步及返回格式。"""
    _sync_environment(snapshot)
    return {
        "status": "restored",
        "run_id": run_id,
        "snapshot_path": str(snapshot),
        "kind": "git_worktree",
        "message": f"Snapshot restored for {run_id}; analysis not re-executed",
    }


def replay_run(
    run_id: str,
    repo_root: Path | str | None = None,
    *,
    execute: bool = False,
    copy_inputs: bool = False,
    executor: Any = None,
    analysis_root: Path | str | None = None,
) -> dict[str, Any]:
    """复现历史运行；默认只组装，显式 execute 才重跑。"""
    repo = Path(repo_root) if repo_root else Path.cwd()
    mgr = SnapshotManager(repo)

    if mgr.snapshots_dir_unsafe:
        logger.warning("快照根路径不是安全目录: run_id=%s path=%s", run_id, mgr.snapshots_dir)
        return {
            "status": "error",
            "run_id": run_id,
            "snapshot_path": str(mgr._snapshot_path(run_id)),
            "kind": "git_archive_error",
            "message": f"快照根路径不是安全目录: {mgr.snapshots_dir}",
        }

    # 旧 worktree 快照继续优先兼容。
    snapshot = mgr.get_worktree_snapshot(run_id)
    if snapshot is not None:
        return _restored_snapshot(run_id, snapshot)

    # 从 Git 根运行且已有普通快照时保持原入口；仅子目录 Git 模式需要核对归档。
    if mgr.git_root_verified and mgr.repo_root == mgr.git_root:
        snapshot = mgr.get_snapshot_path(run_id)
        if snapshot is not None:
            return _restored_snapshot(run_id, snapshot)

    run = _load_run(repo, run_id)
    if run is None:
        if mgr.git_root_error:
            return {
                "status": "error",
                "run_id": run_id,
                "snapshot_path": str(mgr._snapshot_path(run_id)),
                "kind": "git_archive_error",
                "message": mgr.git_root_error,
            }
        snapshot = mgr.get_snapshot_path(run_id)
        if snapshot is not None:
            return _restored_snapshot(run_id, snapshot)
        return {
            "status": "error",
            "run_id": run_id,
            "message": f"Run record not found: {run_id}",
        }
    provenance = (run.meta or {}).get("provenance") or {}
    mode = provenance.get("mode")

    if mgr.git_root_error and mode != "package":
        return {
            "status": "error",
            "run_id": run_id,
            "snapshot_path": str(mgr._snapshot_path(run_id)),
            "kind": "git_archive_error",
            "message": mgr.git_root_error,
        }

    if mode != "git":
        snapshot = mgr.get_snapshot_path(run_id)
        if snapshot is not None:
            return _restored_snapshot(run_id, snapshot)

    if mode == "git":
        if not mgr.git_root_verified:
            return {
                "status": "error",
                "run_id": run_id,
                "snapshot_path": str(mgr._snapshot_path(run_id)),
                "kind": "git_archive_error",
                "message": "无法验证 Git 工作树根: 未获得 rev-parse 成功确认",
            }
        commit = provenance.get("commit")
        if not commit:
            return {
                "status": "error",
                "run_id": run_id,
                "message": f"Run {run_id} has no recorded commit",
            }
        try:
            path = mgr.materialize_snapshot(run_id, commit)
        except SnapshotArchiveMismatch as exc:
            logger.warning(
                "已有快照与 Git 归档不一致: run_id=%s path=%s problems=%s",
                run_id,
                exc.path,
                exc.problems,
            )
            return {
                "status": "error",
                "run_id": run_id,
                "snapshot_path": str(exc.path),
                "kind": "git_archive_mismatch",
                "problems": exc.problems,
                "message": "已有快照与记录提交的完整归档不一致，原目录未修改",
            }
        except (OSError, subprocess.SubprocessError, tarfile.TarError, ValueError) as exc:
            logger.warning("Git 归档恢复失败: run_id=%s", run_id, exc_info=True)
            return {
                "status": "error",
                "run_id": run_id,
                "snapshot_path": str(mgr._snapshot_path(run_id)),
                "kind": "git_archive_error",
                "message": f"Git 归档恢复失败: {exc}",
            }
        _sync_environment(path)
        return {
            "status": "restored",
            "run_id": run_id,
            "snapshot_path": str(path),
            "kind": "git_archive",
            "message": f"Repository materialized at {commit}; analysis not re-executed",
        }

    root = Path(analysis_root).resolve() if analysis_root else _analysis_root(repo, run)
    workspace = ReplayWorkspace(root, run_id)
    boundary_problem = workspace.workspace_boundary_problem(provenance)
    if boundary_problem:
        return {
            "status": "error",
            "run_id": run_id,
            "replay_path": str(workspace.root),
            "problems": [boundary_problem],
            "message": "复现工作区路径无效，未执行",
        }
    authoritative_script = successful_step_script(run)
    script: str | None = None
    if not workspace.exists():
        script = _run_script(run)
        if not script:
            return {
                "status": "error",
                "run_id": run_id,
                "message": f"Run {run_id} has no reproducible script",
            }
        workspace.assemble(
            script=script,
            params=run.params,
            question=run.intent.original_input or run.input.user_input,
            provenance=provenance,
            copy_inputs=copy_inputs,
            authoritative_script=authoritative_script is not None,
        )
    warnings = _build_warnings(provenance)
    if not execute:
        return {
            "status": "restored",
            "run_id": run_id,
            "replay_path": str(workspace.root),
            "kind": "package_recipe",
            "warnings": warnings,
            "message": f"Replay workspace assembled for {run_id}; analysis not re-executed",
        }

    path_issue = workspace.scan_recipe_paths()
    if path_issue is not None:
        issue_messages = {
            "stale_staging_path": (
                "复现配方包含旧版临时路径，未执行；"
                "请用 --analysis-root 指定新的分析根重新组装，以保留现有复现目录"
            ),
            "recipe_read_failed": "复现配方读取失败，未执行",
            "unsafe_workspace_path": "复现工作区包含符号链接或 junction，未执行",
        }
        return {
            "status": "error",
            "run_id": run_id,
            "replay_path": str(workspace.root),
            "problems": [path_issue[1]],
            "message": issue_messages.get(path_issue[0], "复现路径校验失败，未执行"),
        }
    script_problems = (
        workspace.verify_script_identity(authoritative_script, provenance)
        if authoritative_script is not None
        else []
    )
    problems = workspace.verify_inputs(provenance)
    problems.extend(workspace.verify_copied_inputs(provenance))
    problems.extend(script_problems)
    if problems:
        return {
            "status": "error",
            "run_id": run_id,
            "replay_path": str(workspace.root),
            "problems": problems,
            "message": (script_problems[0] if script_problems else "输入校验失败，未执行复现"),
        }
    if executor is None:
        from src.analysis.r_executor import RExecutor

        r_home = _bundled_r_home()
        executor = RExecutor(r_home=str(r_home)) if r_home else RExecutor()
    try:
        completed = executor.execute_script(str(workspace.script_path))
    except Exception as exc:  # noqa: BLE001 - 复现失败要返回结构化结果
        stderr = getattr(exc, "stderr", "") or str(exc)
        return {
            "status": "error",
            "run_id": run_id,
            "replay_path": str(workspace.root),
            "message": f"复现执行失败: {stderr}",
        }
    differences = workspace.compare_outputs(provenance)
    if differences:
        return {
            "status": "error",
            "run_id": run_id,
            "replay_path": str(workspace.root),
            "differences": differences,
            "message": "输出哈希与记录不一致",
        }
    return {
        "status": "reproduced",
        "run_id": run_id,
        "replay_path": str(workspace.root),
        "returncode": completed.returncode,
        "warnings": warnings,
        "message": f"Replay reproduced outputs for {run_id}",
    }
