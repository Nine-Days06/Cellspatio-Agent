"""单细胞阶段只读查看。"""

import json

from src.control.stage_view import list_single_cell_stages
from src.ui.session_store import SessionStore


def _add_qc_run(store: SessionStore, session_id: str, run_id: str, directory) -> None:
    with store._conn() as conn:
        conn.execute(
            "INSERT INTO qc_runs (run_id, session_id, directory, evidence) VALUES (?, ?, ?, ?)",
            (run_id, session_id, str(directory), json.dumps({})),
        )


def test_list_single_cell_stages_reads_script_and_artifacts(tmp_path):
    """列出已完成阶段、脚本、元数据与产物指纹。"""
    db = tmp_path / ".cellspatio" / "sessions.db"
    db.parent.mkdir()
    store = SessionStore(db)
    session_id = store.create_session("单细胞")
    qc_dir = tmp_path / "sc_qc" / "run-1"
    qc_dir.mkdir(parents=True)
    (qc_dir / "script.R").write_text("print('qc')", encoding="utf-8")
    (qc_dir / "metadata.json").write_text(
        json.dumps({"status": "completed", "artifacts": {"qc.csv": {"sha256": "abc"}}}),
        encoding="utf-8",
    )
    _add_qc_run(store, session_id, "run-1", qc_dir)

    result = list_single_cell_stages("run-1", session_id, tmp_path, store=store)

    assert result["status"] == "ok"
    assert result["stages"][0]["stage"] == "qc"
    assert result["stages"][0]["script"] == "print('qc')"
    assert result["stages"][0]["artifacts"] == {"qc.csv": {"sha256": "abc"}}


def test_list_single_cell_stages_requires_session(tmp_path):
    """没有会话无法定位阶段目录。"""
    try:
        list_single_cell_stages("run-1", None, tmp_path)
    except ValueError as exc:
        assert "--session" in str(exc)
    else:
        raise AssertionError("expected ValueError")
