"""已完成单细胞运行的固定阶段只读查看。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.control.provenance import path_record
from src.ui.run_snapshot import RunSnapshot
from src.ui.session_store import SessionStore


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _stage_entry(stage: str, directory: Path) -> dict[str, Any]:
    """读取单阶段的脚本、元数据和产物指纹；只读不执行。"""
    if not directory.is_dir():
        return {"stage": stage, "directory": str(directory), "status": "missing"}
    script_path = directory / "script.R"
    metadata_path = directory / "metadata.json"
    summary_path = directory / "summary.json"
    metadata = _read_json(metadata_path) or _read_json(summary_path) or {}
    artifacts = metadata.get("artifacts")
    if not isinstance(artifacts, dict):
        artifacts = {
            path.name: path_record(path)
            for path in sorted(directory.iterdir())
            if path.is_file() and not path.is_symlink()
        }
    return {
        "stage": stage,
        "directory": str(directory),
        "status": "ok",
        "script": script_path.read_text(encoding="utf-8") if script_path.is_file() else None,
        "metadata": metadata,
        "artifacts": artifacts,
    }


def list_single_cell_stages(
    run_id: str,
    session_id: str | None,
    root: Path | str,
    *,
    store: SessionStore | None = None,
) -> dict[str, Any]:
    """列出已完成单细胞运行的固定阶段；缺少父阶段证据不补跑。"""
    base = Path(root).resolve()
    if not session_id:
        raise ValueError("查看单细胞阶段需要 --session")
    if store is None:
        db_path = base / ".cellspatio" / "sessions.db"
        if not db_path.is_file():
            raise ValueError(f"会话数据库不存在: {db_path}")
        store = SessionStore(db_path)
    run = store.get_qc_run(session_id, run_id)
    if run is None:
        raise ValueError(f"单细胞运行不存在: {run_id}")
    snapshot = RunSnapshot.coerce(run)
    stages = []
    for stage, raw in snapshot.stage_dirs():
        directory = Path(raw)
        if not directory.is_absolute():
            directory = base / directory
        stages.append(_stage_entry(stage, directory.resolve()))
    return {"status": "ok", "run_id": run_id, "stages": stages}
