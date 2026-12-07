"""Replay 复现接口测试。"""

import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import pytest

import src.cli.replay as replay_cli
from src.control.provenance import path_record, sha256_file, sha256_text
from src.control.replay import replay_run
from src.control.snapshot_manager import SnapshotManager
from src.control.wrroc_store import WRROCStore
from src.schemas.workflow import (
    WorkflowInput,
    WorkflowIntent,
    WorkflowOutput,
    WorkflowRun,
    WorkflowStep,
)


def test_replay_restores_snapshot():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        import subprocess

        subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
        (repo / "src" / "analysis").mkdir(parents=True)
        (repo / "data").mkdir()
        (repo / "data" / "input.csv").write_text("a,b\n1,2\n")
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True)

        # 创建快照
        mgr = SnapshotManager(repo_root=repo)
        snap_path = mgr.create_snapshot("run-replay")

        # 模拟 WRROC 记录（在 worktree 中写入结果）
        (snap_path / "out.de_results.csv").write_text("gene,padj\nG1,0.01\n")
        subprocess.run(["git", "add", "."], cwd=snap_path, check=True)
        subprocess.run(["git", "commit", "-m", "Analysis result"], cwd=snap_path, check=True)

        # Replay：应恢复到 worktree 并可读取结果
        result = replay_run("run-replay", repo_root=repo)
        assert result["status"] == "restored"
        assert "analysis not re-executed" in result["message"]
        assert result["snapshot_path"] == str(mgr.get_snapshot_path("run-replay"))
        assert (Path(result["snapshot_path"]) / "out.de_results.csv").exists()


def test_replay_missing_snapshot_returns_error():
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()

        result = replay_run("run-missing", repo_root=repo)

        assert result["status"] == "error"
        assert "run-missing" in result["message"]


def test_cli_exit_code_follows_restore_status(monkeypatch):
    monkeypatch.setattr(
        replay_cli, "replay_run", lambda run_id, repo_root=None: {"status": "restored"}
    )
    assert replay_cli.main(["run-1"]) == 0
    monkeypatch.setattr(
        replay_cli, "replay_run", lambda run_id, repo_root=None: {"status": "error"}
    )
    assert replay_cli.main(["run-1"]) == 1


def _git(repo: Path, *args: str) -> str:
    """执行真实 Git 命令并返回标准输出。"""
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _init_git_repo(repo: Path) -> None:
    """初始化带固定提交身份的测试仓库。"""
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@test.com")
    _git(repo, "config", "user.name", "Test")


def _write_git_run(run_dir: Path, run_id: str, commit: str) -> None:
    """在指定运行目录写入 Git 模式 WRROC 记录。"""
    run = WorkflowRun(
        run_id=run_id,
        intent=WorkflowIntent(type="analysis", original_input="QC"),
        params={},
        input=WorkflowInput(user_input="QC", context={}),
        outputs=[],
        meta={"provenance": {"mode": "git", "commit": commit}},
    )
    WRROCStore(run_dir / ".wrroc").persist(run)


@pytest.mark.parametrize("nested_name", ["nested", "generated"])
@pytest.mark.parametrize("explicit_repo", [False, True])
def test_cli_git_replay_archives_worktree_root_from_nested_run(
    tmp_path, monkeypatch, capsys, nested_name, explicit_repo
):
    """默认 cwd 与 --repo 都从 Git 根归档记录提交，而非只归档运行子目录。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("recorded tree", encoding="utf-8")
    if nested_name == "nested":
        (repo / "nested").mkdir()
        (repo / "nested" / "local.txt").write_text("nested recorded", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")

    (repo / "root.txt").write_text("later HEAD", encoding="utf-8")
    _git(repo, "add", "root.txt")
    _git(repo, "commit", "-m", "later")

    run_dir = repo / nested_name
    run_dir.mkdir(exist_ok=True)
    _write_git_run(run_dir, "run-git", commit)
    monkeypatch.chdir(run_dir)
    argv = ["run-git"]
    if explicit_repo:
        argv.extend(["--repo", str(run_dir)])

    assert replay_cli.main(argv) == 0
    result = json.loads(capsys.readouterr().out)
    snapshot = run_dir / "snapshots" / "run-git"

    assert result["snapshot_path"] == str(snapshot)
    assert (snapshot / "root.txt").read_text(encoding="utf-8") == "recorded tree"
    if nested_name == "nested":
        assert (snapshot / "nested" / "local.txt").read_text(encoding="utf-8") == "nested recorded"
    else:
        assert not (snapshot / "generated").exists()
    assert not (snapshot / ".git").exists()


def test_cli_git_replay_reuses_complete_snapshot_and_preserves_extra_files(
    tmp_path, monkeypatch, capsys
):
    """完整归档快照可复用，附加本地文件不因重复恢复被覆盖。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    (repo / "nested" / "local.txt").write_text("local", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")

    snapshot = SnapshotManager(repo / "nested").materialize_snapshot("run-git", commit)
    extra = snapshot / "nested" / "extra.txt"
    extra.write_text("keep", encoding="utf-8")
    _write_git_run(repo / "nested", "run-git", commit)
    monkeypatch.chdir(repo / "nested")

    assert replay_cli.main(["run-git"]) == 0
    result = json.loads(capsys.readouterr().out)

    assert result["snapshot_path"] == str(snapshot)
    assert extra.read_text(encoding="utf-8") == "keep"


def test_cli_git_replay_accepts_registered_nested_worktree(tmp_path, monkeypatch, capsys):
    """nested 真实登记的旧 worktree 直接复用，并保留其本地编辑。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("recorded", encoding="utf-8")
    (repo / "nested").mkdir()
    (repo / "nested" / "local.txt").write_text("nested", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    run_dir = repo / "nested"
    _write_git_run(run_dir, "run-legacy", commit)
    snapshot = SnapshotManager(run_dir).create_snapshot("run-legacy")
    edited = snapshot / "root.txt"
    edited.write_text("local worktree edit", encoding="utf-8")
    monkeypatch.chdir(run_dir)

    assert replay_cli.main(["run-legacy"]) == 0
    result = json.loads(capsys.readouterr().out)

    assert result["status"] == "restored"
    assert result["kind"] == "git_worktree"
    assert result["snapshot_path"] == str(snapshot)
    assert edited.read_text(encoding="utf-8") == "local worktree edit"


def test_nested_worktree_lookup_rejects_other_record_directory(tmp_path):
    """同名 run 的旧 worktree 只能属于当前运行目录的 snapshots 路径。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("recorded", encoding="utf-8")
    (repo / "nested-a").mkdir()
    (repo / "nested-b").mkdir()
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    registered = SnapshotManager(repo / "nested-a").create_snapshot("run-shared")
    mgr_b = SnapshotManager(repo / "nested-b")
    fake = mgr_b.snapshots_dir / "run-shared"
    fake.mkdir()
    (fake / ".git").write_text("gitdir: not-a-registration\n", encoding="utf-8")

    assert registered == repo / "nested-a" / "snapshots" / "run-shared"
    assert mgr_b.get_worktree_snapshot("run-shared") is None


def test_nested_worktree_lookup_does_not_resolve_junction_alias(tmp_path):
    """登记路径按字面身份匹配，不把 junction 解析成另一个合法路径。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("recorded", encoding="utf-8")
    (repo / "nested-a").mkdir()
    (repo / "nested-b").mkdir()
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    registered = SnapshotManager(repo / "nested-a").create_snapshot("run-alias")
    mgr_b = SnapshotManager(repo / "nested-b")
    alias = mgr_b.snapshots_dir / "run-alias"
    _make_junction(alias, registered)

    try:
        assert mgr_b.get_worktree_snapshot("run-alias") is None
    finally:
        _remove_junction(alias)


def test_nested_worktree_registry_failure_is_logged(tmp_path, monkeypatch, caplog):
    """读取真实 Git 登记异常时记录日志，并返回没有旧 worktree。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "nested").mkdir()
    mgr = SnapshotManager(repo / "nested")
    real_run = subprocess.run

    def unavailable_registry(command, *args, **kwargs):
        if command[:3] == ["git", "worktree", "list"]:
            raise subprocess.TimeoutExpired(command, kwargs.get("timeout", 10))
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", unavailable_registry)

    assert mgr.get_worktree_snapshot("run-registry-timeout") is None
    assert "读取 Git 工作树登记失败" in caplog.text


@pytest.mark.parametrize("root_failure", ["timeout", "nonzero", "empty"])
@pytest.mark.parametrize("existing_snapshot", [False, True])
def test_git_root_resolution_failure_never_falls_back_to_nested_run(
    tmp_path, monkeypatch, caplog, root_failure, existing_snapshot
):
    """工作树根短暂无法验证时不归档子树，也不放行运行目录下的普通快照。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    run_dir = repo / "nested"
    _write_git_run(run_dir, "run-root-timeout", commit)
    snapshot = run_dir / "snapshots" / "run-root-timeout"
    if existing_snapshot:
        snapshot.mkdir(parents=True)
        (snapshot / "stale.txt").write_text("keep", encoding="utf-8")

    real_run = subprocess.run
    failed_root_resolution = False
    archive_called = False

    def transient_git(command, *args, **kwargs):
        nonlocal failed_root_resolution, archive_called
        if command == ["git", "rev-parse", "--show-toplevel"] and not failed_root_resolution:
            failed_root_resolution = True
            if root_failure == "timeout":
                raise subprocess.TimeoutExpired(command, kwargs.get("timeout", 10))
            if root_failure == "nonzero":
                return subprocess.CompletedProcess(command, 1, "", "probe failed")
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[:2] == ["git", "archive"]:
            archive_called = True
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", transient_git)

    result = replay_run("run-root-timeout", repo_root=run_dir)

    assert result["status"] == "error"
    assert result["kind"] == "git_archive_error"
    assert archive_called is False
    assert not (snapshot / "root.txt").exists()
    if existing_snapshot:
        assert (snapshot / "stale.txt").read_text(encoding="utf-8") == "keep"
    else:
        assert not snapshot.exists()
    assert "工作树根" in caplog.text


def test_replay_keeps_registered_worktree_when_root_resolution_fails(tmp_path, monkeypatch):
    """工作树根查询短暂超时时，已登记的旧 worktree 仍按原入口恢复。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    run_dir = repo / "nested"
    _write_git_run(run_dir, "run-worktree-timeout", commit)
    snapshot = SnapshotManager(run_dir).create_snapshot("run-worktree-timeout")
    edited = snapshot / "root.txt"
    edited.write_text("local worktree edit", encoding="utf-8")
    real_run = subprocess.run
    failed_root_resolution = False

    def transient_git(command, *args, **kwargs):
        nonlocal failed_root_resolution
        if command == ["git", "rev-parse", "--show-toplevel"] and not failed_root_resolution:
            failed_root_resolution = True
            raise subprocess.TimeoutExpired(command, kwargs.get("timeout", 10))
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", transient_git)

    result = replay_run("run-worktree-timeout", repo_root=run_dir)

    assert result["status"] == "restored"
    assert result["kind"] == "git_worktree"
    assert result["snapshot_path"] == str(snapshot)
    assert edited.read_text(encoding="utf-8") == "local worktree edit"


@pytest.mark.parametrize("existing_snapshot", [False, True])
def test_explicit_git_record_without_discovered_root_returns_error(
    tmp_path, monkeypatch, existing_snapshot
):
    """无 Git 标记的显式 Git 记录不得把运行目录 fallback 当作根。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    _write_git_run(repo, "run-no-git", "deadbeef")
    snapshot = repo / "snapshots" / "run-no-git"
    if existing_snapshot:
        snapshot.mkdir(parents=True)
        (snapshot / "stale.txt").write_text("keep", encoding="utf-8")
    real_run = subprocess.run
    archive_called = False

    def track_git(command, *args, **kwargs):
        nonlocal archive_called
        if command == ["git", "rev-parse", "--show-toplevel"]:
            return subprocess.CompletedProcess(command, 128, "", "not a git repository")
        if command[:2] == ["git", "archive"]:
            archive_called = True
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", track_git)
    monkeypatch.setattr(SnapshotManager, "_has_git_marker", lambda self: False)

    result = replay_run("run-no-git", repo_root=repo)

    assert result["status"] == "error"
    assert result["kind"] == "git_archive_error"
    assert "无法验证 Git 工作树根" in result["message"]
    assert archive_called is False
    if existing_snapshot:
        assert (snapshot / "stale.txt").read_text(encoding="utf-8") == "keep"
    else:
        assert not snapshot.exists()


def _make_junction(link: Path, target: Path) -> None:
    """创建 Windows 目录 junction，不支持时跳过。"""
    if os.name != "nt":
        pytest.skip("仅 Windows 支持目录 junction")
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        pytest.skip(f"当前环境无法创建目录 junction: {completed.stderr.strip()}")


def _remove_junction(path: Path) -> None:
    """只删除 junction 本身，不遍历其目标内容。"""
    subprocess.run(["cmd", "/c", "rmdir", str(path)], capture_output=True, check=False)


def test_nested_replay_rejects_junction_snapshots_root_without_writes(tmp_path):
    """nested 的 snapshots 祖先是 junction 时，外部目标不得被加锁或写入。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    run_dir = repo / "nested"
    _write_git_run(run_dir, "run-junction-parent", commit)
    external_snapshots = tmp_path / "external-snapshots"
    external_snapshots.mkdir()
    snapshots_link = run_dir / "snapshots"
    _make_junction(snapshots_link, external_snapshots)

    try:
        result = replay_run("run-junction-parent", repo_root=run_dir)
    finally:
        _remove_junction(snapshots_link)

    assert result["status"] == "error"
    assert result["kind"] == "git_archive_error"
    assert "不是安全目录" in result["message"]
    assert list(external_snapshots.iterdir()) == []


def test_nested_snapshot_rejects_junction_target(tmp_path):
    """nested 普通快照根为 junction 时不得被当作可复用目录。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    (repo / "nested" / "local.txt").write_text("nested", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    run_dir = repo / "nested"
    _write_git_run(run_dir, "run-junction-root", commit)
    complete = tmp_path / "complete"
    (complete / "nested").mkdir(parents=True)
    (complete / "root.txt").write_text("root", encoding="utf-8")
    (complete / "nested" / "local.txt").write_text("nested", encoding="utf-8")
    snapshot = SnapshotManager(run_dir).snapshots_dir / "run-junction-root"
    _make_junction(snapshot, complete)

    try:
        result = replay_run("run-junction-root", repo_root=run_dir)
    finally:
        _remove_junction(snapshot)

    assert result["status"] == "error"
    assert result["kind"] == "git_archive_error"
    assert "不是安全目录" in result["message"]


def test_nested_snapshot_rejects_required_junction_directory(tmp_path):
    """归档必需子目录是 junction 时，即使内容一致也不得复用。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    (repo / "nested" / "local.txt").write_text("nested", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    run_dir = repo / "nested"
    _write_git_run(run_dir, "run-junction-child", commit)
    mgr = SnapshotManager(run_dir)
    snapshot = mgr.snapshots_dir / "run-junction-child"
    (snapshot / "_data").mkdir(parents=True)
    (snapshot / "root.txt").write_text("root", encoding="utf-8")
    (snapshot / "_data" / "local.txt").write_text("nested", encoding="utf-8")
    _make_junction(snapshot / "nested", snapshot / "_data")

    try:
        result = replay_run("run-junction-child", repo_root=run_dir)
    finally:
        _remove_junction(snapshot / "nested")

    assert result["status"] == "error"
    assert result["kind"] == "git_archive_mismatch"
    assert any(item["path"] == "nested" for item in result["problems"])


def test_concurrent_nested_replays_publish_one_complete_snapshot(tmp_path):
    """两个真实 CLI 并发发布同一快照时都成功复用完整结果。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    (repo / "nested" / "local.txt").write_text("nested", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    run_dir = repo / "nested"
    _write_git_run(run_dir, "run-concurrent", commit)
    mgr = SnapshotManager(run_dir)
    env = os.environ.copy()
    source_root = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = source_root + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    processes: list[subprocess.Popen[str]] = []

    with mgr._snapshot_lock():
        for _ in range(2):
            processes.append(
                subprocess.Popen(
                    [sys.executable, "-m", "src.cli.replay", "run-concurrent"],
                    cwd=run_dir,
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            extracts = [
                path
                for path in mgr.snapshots_dir.iterdir()
                if path.is_dir() and path.name.startswith(".run-concurrent-")
            ]
            if len(extracts) == 2:
                break
            time.sleep(0.05)
        assert len(extracts) == 2

    outputs = []
    for process in processes:
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 0, stderr
        outputs.append(json.loads(stdout))

    assert {item["status"] for item in outputs} == {"restored"}
    assert {item["kind"] for item in outputs} == {"git_archive"}
    assert {item["snapshot_path"] for item in outputs} == {
        str(mgr.snapshots_dir / "run-concurrent")
    }
    assert (mgr.snapshots_dir / "run-concurrent" / "root.txt").is_file()
    lock_file = mgr.snapshots_dir / ".snapshot-publish.lock"
    assert lock_file.is_file()
    assert lock_file.stat().st_size == 0
    assert not [
        path for path in mgr.snapshots_dir.iterdir() if path.name.startswith(".run-concurrent-")
    ]


def test_cli_git_replay_reports_tar_error_as_json(tmp_path, monkeypatch, capsys, caplog):
    """损坏归档异常转为结构化 CLI 错误并记录日志。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    run_dir = repo / "nested"
    _write_git_run(run_dir, "run-bad-tar", commit)

    def raise_bad_tar(tar: tarfile.TarFile, destination: Path) -> None:
        raise tarfile.TarError("bad archive")

    monkeypatch.setattr(SnapshotManager, "_safe_extract", staticmethod(raise_bad_tar))
    monkeypatch.chdir(run_dir)

    assert replay_cli.main(["run-bad-tar"]) == 1
    result = json.loads(capsys.readouterr().out)

    assert result["status"] == "error"
    assert result["kind"] == "git_archive_error"
    assert "bad archive" in result["message"]
    assert "Git 归档恢复失败" in caplog.text


def test_cli_git_replay_rejects_incomplete_snapshot_and_preserves_directory(
    tmp_path, monkeypatch, capsys, caplog
):
    """旧子树快照无法证明完整时不覆盖原目录，并返回结构化失败。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    (repo / "nested").mkdir()
    (repo / "nested" / "local.txt").write_text("local", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")

    snapshot = repo / "nested" / "snapshots" / "run-git"
    snapshot.mkdir(parents=True)
    (snapshot / "local.txt").write_text("stale", encoding="utf-8")
    (snapshot / "root.txt").mkdir()
    additional = snapshot / "keep.txt"
    additional.write_text("keep", encoding="utf-8")
    _write_git_run(repo / "nested", "run-git", commit)
    monkeypatch.chdir(repo / "nested")

    assert replay_cli.main(["run-git"]) == 1
    result = json.loads(capsys.readouterr().out)

    assert result["status"] == "error"
    assert result["kind"] == "git_archive_mismatch"
    assert "已有快照与 Git 归档不一致" in caplog.text
    assert result["snapshot_path"] == str(snapshot)
    assert {problem["path"] for problem in result["problems"]} == {
        "root.txt",
        "nested",
        "nested/local.txt",
    }
    assert additional.read_text(encoding="utf-8") == "keep"
    assert (snapshot / "local.txt").read_text(encoding="utf-8") == "stale"


def test_cli_git_replay_restores_true_empty_commit_from_nested_run(tmp_path, monkeypatch, capsys):
    """从运行子目录恢复真正的空提交，并写到公共快照位置。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    _git(repo, "commit", "--allow-empty", "-m", "empty")
    commit = _git(repo, "rev-parse", "HEAD")
    _write_git_run(repo / "nested", "run-empty", commit)
    monkeypatch.chdir(repo / "nested")

    assert replay_cli.main(["run-empty"]) == 0
    result = json.loads(capsys.readouterr().out)
    snapshot = repo / "nested" / "snapshots" / "run-empty"

    assert result["snapshot_path"] == str(snapshot)
    assert snapshot.is_dir()
    assert list(snapshot.iterdir()) == []


def test_replay_package_keeps_existing_plain_snapshot(tmp_path, monkeypatch):
    """包配方已有普通快照继续走原快路，不进入 Git 归档核对。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    snapshot = repo / "snapshots" / "run-pack"
    snapshot.mkdir(parents=True)
    (snapshot / "extra.txt").write_text("keep", encoding="utf-8")
    real_run = subprocess.run

    def missing_git(command, *args, **kwargs):
        if command == ["git", "rev-parse", "--show-toplevel"]:
            raise OSError("git unavailable")
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", missing_git)

    result = replay_run("run-pack", repo_root=repo, analysis_root=tmp_path / "analysis")

    assert result["status"] == "restored"
    assert result["snapshot_path"] == str(snapshot)
    assert (snapshot / "extra.txt").read_text(encoding="utf-8") == "keep"


def test_replay_package_under_git_ancestor_survives_git_probe_failure(tmp_path, monkeypatch):
    """包模式运行目录位于真实 Git 内时，Git 探测失败仍复用已有快照。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    run_dir = repo / "package-run"
    run_dir.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(run_dir, output, [source], "run-pack-git-parent")
    snapshot = run_dir / "snapshots" / "run-pack-git-parent"
    real_run = subprocess.run

    def missing_git(command, *args, **kwargs):
        if command == ["git", "rev-parse", "--show-toplevel"]:
            raise OSError("git unavailable")
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", missing_git)

    result = replay_run(
        "run-pack-git-parent",
        repo_root=run_dir,
        analysis_root=tmp_path / "analysis",
    )

    assert result["status"] == "restored"
    assert result["kind"] == "package_recipe"

    snapshot.mkdir(parents=True)
    (snapshot / "extra.txt").write_text("keep", encoding="utf-8")
    result = replay_run(
        "run-pack-git-parent",
        repo_root=run_dir,
        analysis_root=tmp_path / "analysis",
    )

    assert result["status"] == "restored"
    assert result["snapshot_path"] == str(snapshot)
    assert (snapshot / "extra.txt").read_text(encoding="utf-8") == "keep"


def test_replay_at_git_root_keeps_existing_plain_snapshot_fast_path(tmp_path):
    """Git 根调用的既有普通快照保持原入口，不外扩子目录归档核对。"""
    repo = tmp_path / "repo"
    _init_git_repo(repo)
    (repo / "root.txt").write_text("root", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "recorded")
    commit = _git(repo, "rev-parse", "HEAD")
    _write_git_run(repo, "run-git", commit)
    snapshot = repo / "snapshots" / "run-git"
    snapshot.mkdir(parents=True)
    (snapshot / "legacy.txt").write_text("keep", encoding="utf-8")

    result = replay_run("run-git", repo_root=repo)

    assert result["status"] == "restored"
    assert result["snapshot_path"] == str(snapshot)
    assert (snapshot / "legacy.txt").read_text(encoding="utf-8") == "keep"


def _write_package_run(repo: Path, output: Path, inputs: list[Path], run_id: str) -> None:
    """写入一条 package 模式 WRROC 运行，供复现测试使用。"""
    script = (
        f'd <- read.csv("{inputs[0].as_posix()}")\n'
        f'write.csv(data.frame(gene="G1"), "{output.as_posix()}", row.names=FALSE)\n'
    )
    run = WorkflowRun(
        run_id=run_id,
        intent=WorkflowIntent(type="analysis", original_input="差异表达"),
        params={"input_file": str(inputs[0])},
        input=WorkflowInput(user_input="差异表达", context={}),
        outputs=[WorkflowOutput(name="result", path=str(output), type="csv")],
        meta={
            "dynamic_script": {"script": script},
            "provenance": {
                "mode": "package",
                "app_build": "cellspatio-1+abc",
                "inputs": [path_record(item) for item in inputs],
                "outputs": [path_record(output)],
            },
        },
    )
    WRROCStore(repo / ".wrroc").persist(run)


def _write_successful_step_run(
    repo: Path,
    output: Path,
    run_id: str,
    analysis_type: str,
    *,
    input_path: Path | None = None,
    actual_script: str | None = None,
) -> str:
    """写入审批稿与成功稿不同的动态 package 运行，不创建胶囊。"""
    approved = (
        f"approved <- TRUE\n"
        f'write.csv(data.frame(gene="approved"), "{output.as_posix()}", row.names=FALSE)\n'
    )
    actual = actual_script or (
        "actual <- TRUE\n"
        + (f'd <- read.csv("{input_path.as_posix()}")\n' if input_path else "")
        + f'write.csv(data.frame(gene="actual"), "{output.as_posix()}", row.names=FALSE)\n'
    )
    run = WorkflowRun(
        run_id=run_id,
        intent=WorkflowIntent(
            type="analysis",
            analysis_type=analysis_type,
            original_input="差异表达" if analysis_type == "differential_expression" else "空间分析",
        ),
        params={"input_file": str(input_path)} if input_path else {},
        input=WorkflowInput(user_input="复现测试", context={}),
        steps=[
            WorkflowStep(
                step_id="script_execution_0",
                step_type="analysis",
                tool="Rscript",
                params={"script": approved.replace("approved", "failed")},
                output={"status": "error", "error": "first attempt failed"},
            ),
            WorkflowStep(
                step_id="script_execution_1",
                step_type="analysis",
                tool="Rscript",
                params={"script": actual},
                output={"status": "success", "result": {"returncode": 0}},
            ),
        ],
        outputs=[],
        meta={
            "dynamic_script": {"status": "success", "script": approved},
            "provenance": {
                "mode": "package",
                "app_build": "cellspatio-1+abc",
                "script_sha256": sha256_text(approved),
                "inputs": [path_record(input_path)] if input_path else [],
                "outputs": [path_record(output)],
            },
        },
    )
    WRROCStore(repo / ".wrroc").persist(run)
    return actual


class RejectingExecutor:
    """记录执行器是否被误调用。"""

    def __init__(self) -> None:
        self.calls: int = 0

    def execute_script(self, path: str) -> None:
        self.calls += 1
        raise AssertionError(f"不应执行 R: {path}")


def test_replay_package_assembles_recipe_without_executing(tmp_path: Path) -> None:
    """package 模式默认只组装 recipe/script，不执行分析。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")

    result = replay_run("run-pack", repo_root=repo, analysis_root=tmp_path / "analysis")

    assert result["status"] == "restored"
    assert result["kind"] == "package_recipe"
    assert (Path(result["replay_path"]) / "recipe.json").is_file()
    assert (Path(result["replay_path"]) / "script.R").is_file()
    assert result["warnings"] == []


@pytest.mark.parametrize("analysis_type", ["differential_expression", "spatial"])
def test_replay_package_uses_successful_step_script_without_capsule(
    tmp_path: Path, analysis_type: str
) -> None:
    """两种动态分析都从成功步骤组装脚本，并保持源 WRROC 字节不变。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    run_id = f"run-{analysis_type}"
    actual = _write_successful_step_run(repo, output, run_id, analysis_type)
    record_path = repo / ".wrroc" / run_id / "workflow.json"
    before = record_path.read_bytes()

    result = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
    )

    replay_dir = Path(result["replay_path"])
    script = (replay_dir / "script.R").read_text(encoding="utf-8")
    recipe = json.loads((replay_dir / "recipe.json").read_text(encoding="utf-8"))
    assert result["status"] == "restored"
    assert "actual <- TRUE" in script
    assert "approved <- TRUE" not in script
    source_sha256 = sha256_text(actual)
    assert recipe["script_sha256"] == source_sha256
    assert recipe["provenance"]["script_sha256"] == source_sha256
    assert recipe["script_sha256"] != sha256_file(replay_dir / "script.R")
    assert record_path.read_bytes() == before
    assert not (replay_dir / "capsules").exists()


def test_replay_successful_recipe_ignores_unregistered_empty_inputs_directory(
    tmp_path: Path,
) -> None:
    """配方声明原位引用时，空的 inputs 目录不改变脚本路径映射。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_successful_step_run(
        repo,
        output,
        "run-empty-inputs",
        "differential_expression",
        input_path=source,
    )
    assembled = replay_run(
        "run-empty-inputs",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
    )
    replay_dir = Path(assembled["replay_path"])
    assert (
        json.loads((replay_dir / "recipe.json").read_text(encoding="utf-8"))["copied_inputs"] == []
    )
    (replay_dir / "inputs").mkdir()

    class FakeExecutor:
        returncode = 0

        def execute_script(self, path: str) -> "FakeExecutor":
            (Path(path).parent / "outputs" / "result.csv").write_text(
                "gene\nG1\n", encoding="utf-8"
            )
            return self

    result = replay_run(
        "run-empty-inputs",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=FakeExecutor(),
    )

    assert result["status"] == "reproduced"


@pytest.mark.parametrize("newline", ["\r\n", "\r\r\n"])
def test_replay_successful_recipe_accepts_windows_line_endings(
    tmp_path: Path, newline: str
) -> None:
    """成功稿含 CRLF/CRCRLF 时，按实际组装写入规则比较脚本字节。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    actual = (
        f"actual <- TRUE{newline}"
        f'write.csv(data.frame(gene="actual"), "{output.as_posix()}", row.names=FALSE){newline}'
    )
    run_id = "run-crlf" if newline == "\r\n" else "run-crcrlf"
    _write_successful_step_run(
        repo,
        output,
        run_id,
        "differential_expression",
        actual_script=actual,
    )
    replay_run(run_id, repo_root=repo, analysis_root=tmp_path / "analysis")

    class FakeExecutor:
        returncode = 0

        def execute_script(self, path: str) -> "FakeExecutor":
            (Path(path).parent / "outputs" / "result.csv").write_text(
                "gene\nG1\n", encoding="utf-8"
            )
            return self

    result = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=FakeExecutor(),
    )

    assert result["status"] == "reproduced"


def test_replay_accepts_04_windows_text_mode_script_bytes(tmp_path: Path) -> None:
    """04 按 Windows 文本模式写出的 CRCRLF 脚本仍可核验并执行。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    actual = (
        "actual <- TRUE\r\n"
        f'write.csv(data.frame(gene="actual"), "{output.as_posix()}", '
        "row.names=FALSE)\r\n"
    )
    run_id = "run-04-crlf"
    _write_successful_step_run(
        repo,
        output,
        run_id,
        "differential_expression",
        actual_script=actual,
    )
    replay_run(run_id, repo_root=repo, analysis_root=tmp_path / "analysis")
    script_path = tmp_path / "analysis" / "replays" / run_id / "script.R"
    script_path.write_bytes(script_path.read_bytes().replace(b"\n", b"\r\n"))

    class FakeExecutor:
        returncode = 0

        def execute_script(self, path: str) -> "FakeExecutor":
            (Path(path).parent / "outputs" / "result.csv").write_text(
                "gene\nG1\n", encoding="utf-8"
            )
            return self

    result = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=FakeExecutor(),
    )

    assert result["status"] == "reproduced"


def test_replay_package_execute_compares_outputs(tmp_path: Path) -> None:
    """显式 execute 使用注入执行器重跑，并比较输出哈希。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")

    class FakeExecutor:
        returncode = 0

        def execute_script(self, path: str) -> "FakeExecutor":
            replay_output = Path(path).parent / "outputs" / "result.csv"
            replay_output.write_text("gene\nG1\n", encoding="utf-8")
            return self

    result = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=FakeExecutor(),
    )

    assert result["status"] == "reproduced"
    assert result["returncode"] == 0


def test_replay_existing_legacy_recipe_executes_without_dynamic_or_capsule(
    tmp_path: Path,
) -> None:
    """无权威成功稿的既有合法配方沿用04入口，不重新查缺失胶囊。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    analysis_root = tmp_path / "analysis"
    workspace_root = analysis_root / "replays" / "run-legacy-existing"
    workspace_root.mkdir(parents=True)
    published_output = workspace_root / "outputs" / output.name
    published_output.parent.mkdir()
    script = (
        f'd <- read.csv("{source.as_posix()}")\n'
        f'write.csv(d, "{published_output.as_posix()}", row.names=FALSE)\n'
    )
    provenance = {
        "mode": "package",
        "app_build": "cellspatio-1+abc",
        "inputs": [path_record(source)],
        "outputs": [path_record(output)],
    }
    run = WorkflowRun(
        run_id="run-legacy-existing",
        intent=WorkflowIntent(type="analysis", original_input="差异表达"),
        params={"input_file": str(source)},
        input=WorkflowInput(user_input="差异表达", context={}),
        outputs=[
            WorkflowOutput(
                name="capsule",
                path=str(tmp_path / "missing-capsule"),
                type="other",
            )
        ],
        meta={"provenance": provenance},
    )
    WRROCStore(repo / ".wrroc").persist(run)
    (workspace_root / "script.R").write_text(script, encoding="utf-8")
    (workspace_root / "recipe.json").write_text(
        json.dumps(
            {
                "script_sha256": sha256_text(script),
                "provenance": provenance,
                "copied_inputs": [],
            }
        ),
        encoding="utf-8",
    )

    class FakeExecutor:
        returncode = 0
        calls = 0

        def execute_script(self, path: str) -> "FakeExecutor":
            self.calls += 1
            (Path(path).parent / "outputs" / "result.csv").write_text(
                "gene\nG1\n", encoding="utf-8"
            )
            return self

    executor = FakeExecutor()
    result = replay_run(
        "run-legacy-existing",
        repo_root=repo,
        analysis_root=analysis_root,
        execute=True,
        executor=executor,
    )

    assert result["status"] == "reproduced"
    assert executor.calls == 1


def test_replay_does_not_promote_registered_stage_script(tmp_path: Path) -> None:
    """固定阶段登记为产物的 script.R 不应成为 replay 可执行入口。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    stage_script = tmp_path / "qc" / "script.R"
    stage_script.parent.mkdir()
    stage_script.write_text("print('fixed qc')\n", encoding="utf-8")
    run = WorkflowRun(
        run_id="run-fixed-stage",
        intent=WorkflowIntent(type="analysis", original_input="QC"),
        input=WorkflowInput(user_input="QC", context={}),
        outputs=[WorkflowOutput(name="script.R", path=str(stage_script), type="other")],
        meta={"provenance": {"mode": "package", "app_build": "cellspatio-1+abc"}},
    )
    WRROCStore(repo / ".wrroc").persist(run)
    executor = RejectingExecutor()

    result = replay_run(
        "run-fixed-stage",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=executor,
    )

    assert result["status"] == "error"
    assert "no reproducible script" in result["message"]
    assert executor.calls == 0


def test_replay_package_rejects_self_consistent_script_replacement_before_execute(
    tmp_path: Path,
) -> None:
    """脚本与配方哈希同时被改写时，仍按运行记录的成功步骤阻断重跑。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    run_id = "run-pack-tampered"
    _write_successful_step_run(repo, output, run_id, "differential_expression")
    assembled = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
    )
    replay_dir = Path(assembled["replay_path"])
    replaced = 'write.csv(data.frame(gene="replaced"), "replaced.csv")\n'
    (replay_dir / "script.R").write_text(replaced, encoding="utf-8")
    recipe_path = replay_dir / "recipe.json"
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    materialized_sha256 = sha256_file(replay_dir / "script.R")
    recipe["script_sha256"] = materialized_sha256
    recipe["provenance"]["script_sha256"] = materialized_sha256
    recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
    executor = RejectingExecutor()

    result = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=executor,
    )

    assert result["status"] == "error"
    assert any("复现脚本与运行记录不一致" in item for item in result["problems"])
    assert "--analysis-root" in result["message"]
    assert executor.calls == 0


def test_replay_package_rejects_changed_recipe_declaration_before_execute(
    tmp_path: Path,
) -> None:
    """实际脚本未变但配方声明被改写时，执行前结构化拒绝。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    run_id = "run-pack-bad-declaration"
    _write_successful_step_run(repo, output, run_id, "spatial")
    assembled = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
    )
    recipe_path = Path(assembled["replay_path"]) / "recipe.json"
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    recipe["script_sha256"] = "forged"
    recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
    executor = RejectingExecutor()

    result = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=executor,
    )

    assert result["status"] == "error"
    assert any("配方声明的脚本哈希不符" in item for item in result["problems"])
    assert executor.calls == 0


def test_replay_package_accepts_legacy_source_hash_after_path_rewrite(
    tmp_path: Path,
) -> None:
    """票04合法配方仍可用：声明可按重写前源稿，实际 script.R 独立核对。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    run_id = "run-pack-legacy-hash"
    actual = _write_successful_step_run(repo, output, run_id, "differential_expression")
    assembled = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
    )
    replay_dir = Path(assembled["replay_path"])
    rewritten = (replay_dir / "script.R").read_text(encoding="utf-8")
    assert rewritten != actual
    recipe_path = replay_dir / "recipe.json"
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    recipe["script_sha256"] = sha256_text(actual)
    recipe["provenance"]["script_sha256"] = sha256_text(actual)
    recipe_path.write_text(json.dumps(recipe), encoding="utf-8")

    class FakeExecutor:
        returncode = 0

        def execute_script(self, path: str) -> "FakeExecutor":
            (Path(path).parent / "outputs" / "result.csv").write_text(
                "gene\nG1\n", encoding="utf-8"
            )
            return self

    result = replay_run(
        run_id,
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=FakeExecutor(),
    )

    assert result["status"] == "reproduced"


def test_replay_package_rejects_missing_input(tmp_path: Path) -> None:
    """重跑前输入缺失直接报错，不进入执行器。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    source.unlink()

    result = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
    )

    assert result["status"] == "error"
    assert any("输入缺失" in item for item in result["problems"])


def test_replay_package_empty_manifest_blocks_changed_published_copy(tmp_path: Path) -> None:
    """清单为空但脚本仍引用正式副本时，副本变化也要阻断。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    assembled = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        copy_inputs=True,
    )
    replay_dir = Path(assembled["replay_path"])
    copied = replay_dir / "inputs" / source.name
    copied.write_text("a,b\n9,9\n", encoding="utf-8")
    recipe_path = replay_dir / "recipe.json"
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    recipe["copied_inputs"] = []
    recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
    executor = RejectingExecutor()

    result = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=executor,
    )

    assert result["status"] == "error"
    assert any("脚本引用了工作区副本" in item for item in result["problems"])
    assert executor.calls == 0


def test_replay_package_empty_manifest_blocks_missing_published_copy(tmp_path: Path) -> None:
    """清单为空且整个正式副本目录丢失时，脚本引用仍要阻断。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    assembled = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        copy_inputs=True,
    )
    replay_dir = Path(assembled["replay_path"])
    shutil.rmtree(replay_dir / "inputs")
    recipe_path = replay_dir / "recipe.json"
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    recipe["copied_inputs"] = []
    recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
    executor = RejectingExecutor()

    result = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=executor,
    )

    assert result["status"] == "error"
    assert any("脚本引用了工作区副本" in item for item in result["problems"])
    assert executor.calls == 0


def test_replay_package_rejects_published_inputs_junction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正式副本目录指向工作区外时，不读取外部内容且不执行。"""
    if os.name != "nt":
        pytest.skip("Windows junction regression")
    monkeypatch.delattr(Path, "is_junction", raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    assembled = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        copy_inputs=True,
    )
    replay_dir = Path(assembled["replay_path"])
    copied_dir = replay_dir / "inputs"
    outside = tmp_path / "outside-recipe"
    outside.mkdir()
    (outside / source.name).write_text("a,b\n1,2\n", encoding="utf-8")
    shutil.rmtree(copied_dir)
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(copied_dir), str(outside)],
        check=True,
        capture_output=True,
    )
    executor = RejectingExecutor()
    try:
        result = replay_run(
            "run-pack",
            repo_root=repo,
            analysis_root=tmp_path / "analysis",
            execute=True,
            executor=executor,
        )
    finally:
        if copied_dir.exists():
            copied_dir.rmdir()

    assert result["status"] == "error"
    assert any("符号链接或 junction" in item for item in result["problems"])
    assert executor.calls == 0


def test_replay_package_rejects_replays_run_junction(tmp_path: Path) -> None:
    """replays 下的 run 根是 junction 时，不读取外部配方也不执行。"""
    if os.name != "nt":
        pytest.skip("Windows junction regression")
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    analysis_root = tmp_path / "analysis"
    replays_dir = analysis_root / "replays"
    replays_dir.mkdir(parents=True)
    outside = tmp_path / "outside-run"
    outside.mkdir()
    (outside / "script.R").write_text('print("outside")\n', encoding="utf-8")
    run_root = replays_dir / "run-pack"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(run_root), str(outside)],
        check=True,
        capture_output=True,
    )
    executor = RejectingExecutor()
    try:
        result = replay_run(
            "run-pack",
            repo_root=repo,
            analysis_root=analysis_root,
            execute=True,
            executor=executor,
        )
    finally:
        if run_root.exists():
            run_root.rmdir()

    assert result["status"] == "error"
    assert any("复现目录不能是符号链接或 junction" in item for item in result["problems"])
    assert executor.calls == 0


@pytest.mark.parametrize("execute", [False, True])
def test_replay_package_rejects_replays_junction_before_assembly(
    tmp_path: Path, execute: bool
) -> None:
    """replays 根是链接且 run 尚未组装时，默认查看和显式执行都提前返回。"""
    if os.name != "nt":
        pytest.skip("Windows junction regression")
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    analysis_root = tmp_path / "analysis"
    analysis_root.mkdir()
    outside = tmp_path / "outside-analysis"
    outside.mkdir()
    replays_dir = analysis_root / "replays"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(replays_dir), str(outside)],
        check=True,
        capture_output=True,
    )
    executor = RejectingExecutor()
    try:
        result = replay_run(
            "run-pack",
            repo_root=repo,
            analysis_root=analysis_root,
            execute=execute,
            executor=executor,
        )
    finally:
        if replays_dir.exists():
            replays_dir.rmdir()

    assert result["status"] == "error"
    assert len(result["problems"]) == 1
    assert any("复现目录不能是符号链接或 junction" in item for item in result["problems"])
    assert executor.calls == 0
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("target_kind", ["outputs_dir", "output_file"])
@pytest.mark.parametrize("execute", [False, True])
def test_replay_package_rejects_existing_output_junction(
    tmp_path: Path, target_kind: str, execute: bool
) -> None:
    """既有 outputs 目录或登记输出目标为链接时，默认查看和显式执行都阻断。"""
    if os.name != "nt":
        pytest.skip("Windows junction regression")
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    assembled = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        copy_inputs=True,
    )
    replay_dir = Path(assembled["replay_path"])
    outputs_dir = replay_dir / "outputs"
    outside = tmp_path / "outside-output"
    outside.mkdir()
    if target_kind == "outputs_dir":
        shutil.rmtree(outputs_dir)
        link_path = outputs_dir
    else:
        link_path = outputs_dir / output.name
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link_path), str(outside)],
        check=True,
        capture_output=True,
    )
    executor = RejectingExecutor()
    try:
        result = replay_run(
            "run-pack",
            repo_root=repo,
            analysis_root=tmp_path / "analysis",
            execute=execute,
            executor=executor,
        )
    finally:
        if link_path.exists():
            link_path.rmdir()

    assert result["status"] == "error"
    assert len(result["problems"]) == 1
    assert any("符号链接或 junction" in item for item in result["problems"])
    assert executor.calls == 0
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize(
    ("recipe_text", "expected"),
    [
        ("[]", "配方清单顶层必须是对象"),
        ('{"copied_inputs": "bad"}', "副本清单格式无效"),
        ('{"copied_inputs": [', "配方清单无法读取"),
    ],
)
def test_replay_package_recipe_shape_errors_are_structured(
    tmp_path: Path, recipe_text: str, expected: str
) -> None:
    """清单顶层、副本字段和 JSON 解码错误都返回结构化输入问题。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    assembled = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        copy_inputs=True,
    )
    recipe_path = Path(assembled["replay_path"]) / "recipe.json"
    recipe_path.write_text(recipe_text, encoding="utf-8")
    executor = RejectingExecutor()

    result = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=executor,
    )

    assert result["status"] == "error"
    assert any(expected in item for item in result["problems"])
    assert executor.calls == 0


def test_replay_package_copy_inputs_checks_used_copy_before_execute(tmp_path: Path) -> None:
    """显式重跑复制配方时，实际副本变化会阻止执行器调用。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_package_run(repo, output, [source], "run-pack")
    assembled = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        copy_inputs=True,
    )
    copied = Path(assembled["replay_path"]) / "inputs" / source.name
    copied.write_text("a,b\n9,9\n", encoding="utf-8")

    class FailingIfCalled:
        def execute_script(self, path: str) -> None:
            raise AssertionError(f"不应执行 R: {path}")

    result = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=tmp_path / "analysis",
        execute=True,
        executor=FailingIfCalled(),
    )

    assert result["status"] == "error"
    assert any("输入副本哈希不一致" in item for item in result["problems"])


def test_replay_package_existing_stale_recipe_is_diagnosed_before_execute(
    tmp_path: Path,
) -> None:
    """已有旧临时路径配方只诊断，不迁移且不调用执行器。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "result.csv"
    output.write_text("gene\nG1\n", encoding="utf-8")
    _write_successful_step_run(repo, output, "run-pack", "differential_expression")
    analysis_root = tmp_path / "analysis"
    workspace_root = analysis_root / "replays" / "run-pack"
    workspace_root.mkdir(parents=True)
    stale = workspace_root.parent / ".run-pack-deadbeef" / "outputs" / output.name
    (workspace_root / "script.R").write_text(
        f'write.csv(data.frame(gene="G1"), "{stale.as_posix()}", row.names=FALSE)\n',
        encoding="utf-8",
    )
    (workspace_root / "recipe.json").write_text('{"copied_inputs": []}', encoding="utf-8")

    class FailingIfCalled:
        def execute_script(self, path: str) -> None:
            raise AssertionError(f"不应执行 R: {path}")

    result = replay_run(
        "run-pack",
        repo_root=repo,
        analysis_root=analysis_root,
        execute=True,
        executor=FailingIfCalled(),
    )

    assert result["status"] == "error"
    assert any("旧版临时路径配方不可执行" in item for item in result["problems"])
    assert "--analysis-root" in result["message"]
