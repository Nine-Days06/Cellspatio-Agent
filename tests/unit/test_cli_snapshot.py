"""snapshot CLI：盘点与安全清理。"""

import json

from src.cli.snapshot import main


def _make_replay(repo, run_id: str) -> None:
    path = repo / "data" / "analysis" / "replays" / run_id
    path.mkdir(parents=True)
    (path / "script.R").write_text("print('x')", encoding="utf-8")


def _make_record(repo, run_id: str) -> None:
    path = repo / ".wrroc" / run_id
    path.mkdir(parents=True)
    (path / "workflow.json").write_text("{}", encoding="utf-8")


def test_audit_runs_over_replay_directories(tmp_path):
    """audit 同时覆盖 replay 目录，并标记无 WRROC 记录的孤儿。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_replay(repo, "run-1")
    _make_record(repo, "run-2")
    _make_replay(repo, "run-2")

    assert main(["audit", "--repo", str(repo)]) == 0


def test_audit_marks_orphan(tmp_path, capsys):
    """没有 WRROC 记录的 replay 应标 orphan。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_replay(repo, "run-orphan")

    assert main(["audit", "--repo", str(repo)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["entries"][0]["orphan"] is True


def test_audit_accepts_explicit_analysis_root(tmp_path, capsys):
    """显式 --analysis-root 指向分析根时，应扫描其下的 replays/。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    root = tmp_path / "analysis"
    replay = root / "replays" / "run-custom"
    replay.mkdir(parents=True)

    assert main(["audit", "--repo", str(repo), "--analysis-root", str(root)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert [entry["run_id"] for entry in result["entries"]] == ["run-custom"]


def test_prune_requires_scope(tmp_path, capsys):
    """prune 默认 dry-run，且必须指定 --orphans 或 --run-id。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_replay(repo, "run-1")

    assert main(["prune", "--repo", str(repo)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "error"
    assert (repo / "data" / "analysis" / "replays" / "run-1").exists()


def test_prune_dry_run_then_apply_orphans(tmp_path, capsys):
    """默认只列出候选，--apply 才真正删除孤儿 replay。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _make_replay(repo, "run-orphan")
    replay = repo / "data" / "analysis" / "replays" / "run-orphan"

    assert main(["prune", "--repo", str(repo), "--orphans"]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["apply"] is False
    assert len(dry["candidates"]) == 1
    assert replay.exists()

    assert main(["prune", "--repo", str(repo), "--orphans", "--apply"]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["deleted"][0]["run_id"] == "run-orphan"
    assert not replay.exists()
