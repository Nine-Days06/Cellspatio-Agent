"""运行溯源：构建信息、Git 状态与文件摘要。"""

import subprocess

from src.control.provenance import (
    capture_provenance,
    mode_and_build,
    path_record,
    project_root,
    read_build_info,
)


def test_project_root_is_application_root():
    """打包后 build-info.json 位于应用根，不能指向 src/。"""
    assert (project_root() / "pyproject.toml").is_file()
    assert (project_root() / "src").is_dir()


def test_read_build_info_returns_none_when_missing_or_corrupt(tmp_path):
    """构建信息缺失或损坏时不能阻断运行记录。"""
    assert read_build_info(tmp_path) is None
    (tmp_path / "build-info.json").write_text("{broken", encoding="utf-8")
    assert read_build_info(tmp_path) is None


def test_mode_and_build_prefers_build_info(tmp_path):
    """有构建信息即为 package，并读取版本。"""
    info = {"app_build": "cellspatio-1.2.3+abc", "app_version": "1.2.3"}
    assert mode_and_build(tmp_path, info) == ("package", "cellspatio-1.2.3+abc", "1.2.3")


def test_mode_and_build_uses_git_commit(tmp_path):
    """没有构建信息时，Git 仓库记为 git 模式。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@e.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "--allow-empty", "-m", "init"], cwd=repo, check=True)

    mode, app_build, app_version = mode_and_build(repo, None)
    assert mode == "git"
    assert app_build == "dev"
    assert app_version is None


def test_path_record_directory_digest_is_order_independent(tmp_path):
    """目录摘要按相对路径排序，创建顺序不影响结果。"""
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    (left / "b.txt").write_text("b", encoding="utf-8")
    (left / "a.txt").write_text("a", encoding="utf-8")
    (right / "a.txt").write_text("a", encoding="utf-8")
    (right / "b.txt").write_text("b", encoding="utf-8")

    assert path_record(left)["sha256"] == path_record(right)["sha256"]


def test_capture_provenance_package_uses_build_env(tmp_path):
    """package 模式直接采用构建期环境指纹，不依赖本机 Git。"""
    build_info = {
        "app_build": "cellspatio-1.0.0+deadbeef",
        "app_version": "1.0.0",
        "env": {"python": "3.12.0", "r": "4.6.0", "packages": {"Seurat": "5.0.0"}},
    }
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")

    record = capture_provenance(
        script="print('hi')",
        inputs=[source],
        repo_root=tmp_path,
        build_info=build_info,
    )

    assert record["mode"] == "package"
    assert record["app_build"] == "cellspatio-1.0.0+deadbeef"
    assert record["commit"] is None
    assert record["env"] == build_info["env"]
    assert record["inputs"][0]["size"] == source.stat().st_size
    assert record["script_sha256"]
