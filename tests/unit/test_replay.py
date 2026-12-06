"""Replay 复现接口测试。"""

import tempfile
from pathlib import Path

import src.cli.replay as replay_cli
from src.control.provenance import path_record
from src.control.replay import replay_run
from src.control.snapshot_manager import SnapshotManager
from src.control.wrroc_store import WRROCStore
from src.schemas.workflow import WorkflowInput, WorkflowIntent, WorkflowOutput, WorkflowRun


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


def _write_package_run(repo: Path, output: Path, inputs: list[Path], run_id: str) -> None:
    """写入一条 package 模式 WRROC 运行，供复现测试使用。"""
    script = f'write.csv(data.frame(gene="G1"), "{output.as_posix()}", row.names=FALSE)\n'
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


def test_replay_package_assembles_recipe_without_executing(tmp_path):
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


def test_replay_package_execute_compares_outputs(tmp_path):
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


def test_replay_package_rejects_missing_input(tmp_path):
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
