"""复现历史运行：旧快照兼容、打包配方组装与显式重跑。"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

from src.config import is_local_mode
from src.control.provenance import project_root, read_build_info
from src.control.replay_workspace import ReplayWorkspace
from src.control.snapshot_manager import SnapshotManager
from src.control.wrroc_store import WRROCStore

logger = logging.getLogger(__name__)


def _load_run(repo_root: Path, run_id: str) -> Any:
    """读取 WRROC 运行记录；不存在返回 None。"""
    return WRROCStore(repo_root / ".wrroc").load(run_id)


def _run_script(run: Any) -> str | None:
    """取实际执行脚本：优先动态脚本，其次胶囊里的 script.R。"""
    dynamic = (run.meta or {}).get("dynamic_script") or {}
    script = dynamic.get("script")
    if isinstance(script, str) and script:
        return script
    for output in run.outputs:
        if output.name == "capsule":
            path = Path(output.path) / "script.R"
            if path.is_file():
                return path.read_text(encoding="utf-8")
    return None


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

    # 旧 worktree 快照继续优先兼容。
    snapshot = mgr.get_snapshot_path(run_id)
    if snapshot is not None:
        _sync_environment(snapshot)
        return {
            "status": "restored",
            "run_id": run_id,
            "snapshot_path": str(snapshot),
            "kind": "git_worktree",
            "message": f"Snapshot restored for {run_id}; analysis not re-executed",
        }

    run = _load_run(repo, run_id)
    if run is None:
        return {
            "status": "error",
            "run_id": run_id,
            "message": f"Run record not found: {run_id}",
        }
    provenance = (run.meta or {}).get("provenance") or {}
    mode = provenance.get("mode")

    if mode == "git":
        commit = provenance.get("commit")
        if not commit:
            return {
                "status": "error",
                "run_id": run_id,
                "message": f"Run {run_id} has no recorded commit",
            }
        path = mgr.materialize_snapshot(run_id, commit)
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

    problems = workspace.verify_inputs(provenance)
    if problems:
        return {
            "status": "error",
            "run_id": run_id,
            "replay_path": str(workspace.root),
            "problems": problems,
            "message": "输入校验失败，未执行复现",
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
