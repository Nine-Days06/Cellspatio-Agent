"""Git 快照管理：旧 worktree 兼容、公共快照根与按 commit 物化目录。"""

from __future__ import annotations

import shutil
import subprocess
import tarfile
import tempfile
import uuid
from pathlib import Path


class SnapshotManager:
    """管理 Git 旧 worktree 快照，并为按需复现生成普通目录。"""

    def __init__(self, repo_root: Path | str):
        self.repo_root = Path(repo_root).resolve()
        self.snapshots_dir = self._resolve_snapshots_dir()
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_snapshots_dir(self) -> Path:
        """快照根统一到主仓库公共 Git 目录的父目录。"""
        if not (self.repo_root / ".git").exists():
            return self.repo_root / "snapshots"
        try:
            completed = subprocess.run(
                ["git", "rev-parse", "--git-common-dir"],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return self.repo_root / "snapshots"
        if completed.returncode != 0 or not completed.stdout.strip():
            return self.repo_root / "snapshots"
        common = Path(completed.stdout.strip())
        if not common.is_absolute():
            common = (self.repo_root / common).resolve()
        return common.parent / "snapshots"

    def _snapshot_path(self, run_id: str) -> Path:
        """快照目录只能位于 snapshots/ 下，run_id 必须是单个路径段。"""
        if (
            not run_id
            or run_id in {".", ".."}
            or "/" in run_id
            or "\\" in run_id
            or Path(run_id).is_absolute()
        ):
            raise ValueError(f"run_id 不能包含路径分隔符: {run_id!r}")
        return self.snapshots_dir / run_id

    def _git_worktrees(self) -> dict[str, Path]:
        """解析 `git worktree list`，返回 {run_id: path} 的旧快照工作树。"""
        if not (self.repo_root / ".git").exists():
            return {}
        try:
            completed = subprocess.run(
                ["git", "worktree", "list", "--porcelain"],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return {}
        if completed.returncode != 0:
            return {}
        worktrees: dict[str, Path] = {}
        path: Path | None = None
        for line in completed.stdout.splitlines():
            if line.startswith("worktree "):
                path = Path(line.removeprefix("worktree ").strip())
            elif line.startswith("branch refs/heads/snapshot/") and path is not None:
                run_id = line.removeprefix("branch refs/heads/snapshot/").strip()
                worktrees[run_id] = path
                path = None
        return worktrees

    def _snapshot_branches(self) -> set[str]:
        """列出只有分支、没有 worktree 的旧快照名。"""
        if not (self.repo_root / ".git").exists():
            return set()
        try:
            completed = subprocess.run(
                ["git", "branch", "--list", "snapshot/*", "--format=%(refname:short)"],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return set()
        if completed.returncode != 0:
            return set()
        return {
            line.strip().removeprefix("snapshot/")
            for line in completed.stdout.splitlines()
            if line.strip().startswith("snapshot/")
        }

    def create_snapshot(self, run_id: str) -> Path:
        """创建旧式 worktree 快照；保留给迁移和显式兼容路径使用。"""
        snap_path = self._snapshot_path(run_id)
        legacy = self._git_worktrees().get(run_id)
        if legacy is not None:
            return legacy
        if snap_path.exists():
            if snap_path.is_symlink() or not snap_path.is_dir():
                raise ValueError(f"快照路径不是安全目录: {snap_path}")
            return snap_path
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "worktree", "add", "-b", f"snapshot/{run_id}", str(snap_path)],
            cwd=self.repo_root,
            check=True,
            capture_output=True,
        )
        return snap_path

    def materialize_snapshot(self, run_id: str, commit: str | None) -> Path:
        """按 commit 用 `git archive` 生成普通目录；已有快照直接返回。"""
        existing = self.get_snapshot_path(run_id)
        if existing is not None:
            return existing
        if not commit:
            raise ValueError(f"缺少可复现的 commit: {run_id}")
        target = self._snapshot_path(run_id)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(dir=self.snapshots_dir, prefix=f".{run_id}-"))
        archive = self.snapshots_dir / f".{run_id}-{uuid.uuid4().hex}.tar"
        try:
            completed = subprocess.run(
                ["git", "archive", "--format=tar", "-o", str(archive), commit],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
            if completed.returncode != 0:
                raise ValueError(f"git archive 失败: {completed.stderr.strip()}")
            # 空提交会生成全零归档，tarfile 无法打开；保留空目录即可。
            try:
                tar = tarfile.open(archive)
            except tarfile.ReadError:
                tree = subprocess.run(
                    ["git", "ls-tree", "-r", "--name-only", commit],
                    cwd=self.repo_root,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=30,
                )
                if tree.returncode != 0 or tree.stdout.strip():
                    raise
                tar = None
            if tar is not None:
                with tar:
                    self._safe_extract(tar, temp_dir)
            if target.exists():  # 并发请求已创建同一目录：不覆盖
                return target
            temp_dir.replace(target)
            return target
        finally:
            archive.unlink(missing_ok=True)
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)

    @staticmethod
    def _safe_extract(tar: tarfile.TarFile, destination: Path) -> None:
        """拒绝绝对路径、`..`、符号链接和硬链接后再解包。"""
        root = destination.resolve()
        for member in tar.getmembers():
            name = member.name.replace("\\", "/")
            if name.startswith("/") or ".." in Path(name).parts:
                raise ValueError(f"归档包含非法路径: {member.name}")
            if member.issym() or member.islnk():
                raise ValueError(f"归档包含链接: {member.name}")
            target = (root / name).resolve()
            if not target.is_relative_to(root):
                raise ValueError(f"归档路径逃逸: {member.name}")
        tar.extractall(destination)

    def delete_snapshot(self, run_id: str, force: bool = False) -> bool:
        """删除旧 worktree 或新式普通目录；普通目录不调用 Git 分支删除。"""
        snap_path = self.get_snapshot_path(run_id)
        if snap_path is None:
            if run_id not in self._snapshot_branches():
                return False
            removed = subprocess.run(
                ["git", "branch", "-D", f"snapshot/{run_id}"],
                cwd=self.repo_root,
                check=False,
                capture_output=True,
            )
            return removed.returncode == 0
        if not (snap_path / ".git").exists():
            shutil.rmtree(snap_path)
            return True
        remove_args = ["git", "worktree", "remove"]
        if force:
            remove_args.append("--force")
        removed = subprocess.run(
            [*remove_args, str(snap_path)],
            cwd=self.repo_root,
            check=False,
            capture_output=True,
        )
        if removed.returncode != 0:
            return False
        subprocess.run(
            ["git", "branch", "-D", f"snapshot/{run_id}"],
            cwd=self.repo_root,
            check=False,
            capture_output=True,
        )
        return True

    def list_snapshots(self) -> dict[str, str]:
        """返回 {run_id: path}，同时覆盖旧 worktree 与新式普通目录。"""
        result: dict[str, str] = {}
        if self.snapshots_dir.is_dir():
            for snap_dir in self.snapshots_dir.iterdir():
                if (
                    snap_dir.is_dir()
                    and not snap_dir.is_symlink()
                    and not snap_dir.name.startswith(".")
                ):
                    result[snap_dir.name] = str(snap_dir)
        for run_id, path in self._git_worktrees().items():
            result.setdefault(run_id, str(path))
        return result

    def audit_entries(self) -> list[dict[str, object]]:
        """盘点快照：worktree、普通目录、只有分支的旧快照。"""
        entries: dict[str, dict[str, object]] = {}
        for run_id, path in self.list_snapshots().items():
            kind = "worktree" if (Path(path) / ".git").exists() else "directory"
            entries[run_id] = {"run_id": run_id, "path": path, "kind": kind}
        for run_id in self._snapshot_branches():
            entries.setdefault(run_id, {"run_id": run_id, "path": None, "kind": "branch"})
        return list(entries.values())

    def get_snapshot_path(self, run_id: str) -> Path | None:
        """查找快照：公共根、旧 worktree；仅有分支时返回 None。"""
        snap_path = self._snapshot_path(run_id)
        if snap_path.exists() and not snap_path.is_symlink() and snap_path.is_dir():
            return snap_path
        legacy = self._git_worktrees().get(run_id)
        if legacy is not None and legacy.exists() and not legacy.is_symlink():
            return legacy
        return None
