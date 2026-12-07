"""Git 快照管理：旧 worktree 兼容、公共快照根与按 commit 物化目录。"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)


class SnapshotArchiveMismatch(ValueError):
    """已有普通快照不能证明与记录提交的完整归档一致。"""

    def __init__(self, run_id: str, path: Path, problems: list[dict[str, str]]) -> None:
        self.run_id = run_id
        self.path = path
        self.problems = problems
        super().__init__(f"快照与 Git 归档不一致: {run_id}")


class SnapshotManager:
    """管理 Git 旧 worktree 快照，并为按需复现生成普通目录。"""

    def __init__(self, repo_root: Path | str):
        self.repo_root = Path(repo_root).resolve()
        self.git_root_verified = False
        self.git_root_error: str | None = None
        self.git_root = self._resolve_git_root()
        self.snapshots_dir = self._resolve_snapshots_dir()
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        requires_nested_safety = self.repo_root != self.git_root or self.git_root_error is not None
        self.snapshots_dir_unsafe = requires_nested_safety and self._is_reparse_point(
            self.snapshots_dir
        )

    def _resolve_git_root(self) -> Path:
        """从运行目录向上定位 Git 工作树根，非 Git 目录回退到运行目录。"""
        try:
            completed = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            if not self._has_git_marker():
                logger.debug("未发现 .git，按非 Git 目录处理: %s", self.repo_root)
                return self.repo_root
            self.git_root_error = f"无法验证 Git 工作树根: {exc}"
            logger.warning("无法验证 Git 工作树根: cwd=%s", self.repo_root, exc_info=True)
            return self.repo_root
        if completed.returncode != 0 or not completed.stdout.strip():
            if self._has_git_marker():
                detail = completed.stderr.strip() or "未返回工作树根"
                self.git_root_error = (
                    f"无法验证 Git 工作树根: code={completed.returncode}, {detail}"
                )
                logger.warning(
                    "Git 工作树根查询失败: cwd=%s code=%s stderr=%s",
                    self.repo_root,
                    completed.returncode,
                    completed.stderr.strip(),
                )
                return self.repo_root
            logger.debug(
                "Git 工作树根查询未返回结果: cwd=%s code=%s stderr=%s",
                self.repo_root,
                completed.returncode,
                completed.stderr.strip(),
            )
            return self.repo_root
        self.git_root_verified = True
        return Path(completed.stdout.strip()).resolve()

    def _has_git_marker(self) -> bool:
        """检查运行目录或祖先是否存在 Git 标记，用于区分非 Git 包目录。"""
        return any((path / ".git").exists() for path in (self.repo_root, *self.repo_root.parents))

    def _resolve_snapshots_dir(self) -> Path:
        """直接 Git 根沿用公共快照根，其余运行目录使用自身 snapshots。"""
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
            logger.warning("读取 Git 公共目录失败: %s", self.repo_root, exc_info=True)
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

    @contextmanager
    def _snapshot_lock(self) -> Iterator[None]:
        """串行化快照最后校验与发布；锁文件保留在 snapshots 根内。"""
        if self.snapshots_dir_unsafe:
            raise ValueError(f"快照根路径不是安全目录: {self.snapshots_dir}")
        lock_path = self.snapshots_dir / ".snapshot-publish.lock"
        with lock_path.open("a+b") as lock_file:
            if os.name == "nt":
                import msvcrt

                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _path_present(path: Path) -> bool:
        """判断路径目录项是否存在，包括无法跟随的链接。"""
        try:
            path.lstat()
        except FileNotFoundError:
            return False
        return True

    @staticmethod
    def _is_reparse_point(path: Path) -> bool:
        """识别符号链接与 Windows junction/reparse point。"""
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            logger.warning("无法检查快照路径 reparse point: %s", path, exc_info=True)
            return True
        attributes = getattr(info, "st_file_attributes", 0)
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        return stat.S_ISLNK(info.st_mode) or bool(attributes & reparse)

    @classmethod
    def _has_reparse_component(cls, root: Path, relative: str) -> bool:
        """检查归档相对路径的每一级目录项，拒绝路径内 reparse point。"""
        parts = Path(relative).parts
        if Path(relative).is_absolute() or ".." in parts:
            return True
        current = root
        for part in parts:
            current = current / part
            if cls._is_reparse_point(current):
                return True
        return False

    @staticmethod
    def _same_path_identity(left: Path, right: Path) -> bool:
        """按绝对字面路径比较身份，不经过 junction 解析。"""
        left_text = os.path.normcase(os.path.abspath(left))
        right_text = os.path.normcase(os.path.abspath(right))
        return left_text == right_text

    def _reuse_existing_snapshot(
        self,
        run_id: str,
        target: Path,
        tar: tarfile.TarFile | None,
    ) -> Path:
        """复核已发布目录；nested 普通目录拒绝 reparse point。"""
        nested = self.repo_root != self.git_root
        unsafe = self._is_reparse_point(target) if nested else target.is_symlink()
        if unsafe or not target.is_dir():
            raise ValueError(f"快照路径不是安全目录: {target}")
        if not nested:
            return target
        problems = self._archive_problems(tar, target)
        if problems:
            raise SnapshotArchiveMismatch(run_id, target, problems)
        return target

    def _git_worktrees(self, cwd: Path | None = None) -> dict[str, Path]:
        """从指定 Git 工作树读取登记，返回 {run_id: path} 的旧快照。"""
        command_root = cwd or self.repo_root
        if not (command_root / ".git").exists() and not (
            self.git_root_error and self._has_git_marker()
        ):
            return {}
        try:
            completed = subprocess.run(
                ["git", "worktree", "list", "--porcelain"],
                cwd=command_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            logger.warning("读取 Git 工作树登记失败: cwd=%s", command_root, exc_info=True)
            return {}
        if completed.returncode != 0:
            logger.debug(
                "Git 工作树登记查询失败: cwd=%s code=%s stderr=%s",
                command_root,
                completed.returncode,
                completed.stderr.strip(),
            )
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
            logger.warning("读取 Git 快照分支失败: cwd=%s", self.repo_root, exc_info=True)
            return set()
        if completed.returncode != 0:
            logger.debug(
                "Git 快照分支查询失败: cwd=%s code=%s stderr=%s",
                self.repo_root,
                completed.returncode,
                completed.stderr.strip(),
            )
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
        """按 commit 从 Git 根生成普通目录；子目录模式核对已有归档。"""
        target = self._snapshot_path(run_id)
        if self.snapshots_dir_unsafe:
            raise ValueError(f"快照根路径不是安全目录: {self.snapshots_dir}")
        legacy = self._git_worktrees().get(run_id)
        if legacy is not None and legacy.exists() and not legacy.is_symlink():
            return legacy
        if self.git_root_error:
            raise ValueError(self.git_root_error)
        if not self.git_root_verified:
            raise ValueError("无法验证 Git 工作树根: 未获得 rev-parse 成功确认")
        if self.repo_root == self.git_root and self._path_present(target):
            return self._reuse_existing_snapshot(run_id, target, None)
        nested = self.repo_root != self.git_root
        if nested and self._is_reparse_point(target):
            raise ValueError(f"快照路径不是安全目录: {target}")
        if target.exists() and (target.is_symlink() or not target.is_dir()):
            raise ValueError(f"快照路径不是安全目录: {target}")
        if not commit:
            raise ValueError(f"缺少可复现的 commit: {run_id}")
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(dir=self.snapshots_dir, prefix=f".{run_id}-"))
        archive = self.snapshots_dir / f".{run_id}-{uuid.uuid4().hex}.tar"
        tar: tarfile.TarFile | None = None
        try:
            completed = subprocess.run(
                ["git", "archive", "--format=tar", "-o", str(archive), commit],
                cwd=self.git_root,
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
                    cwd=self.git_root,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=30,
                )
                if tree.returncode != 0 or tree.stdout.strip():
                    raise
            if tar is not None:
                self._safe_extract(tar, temp_dir)
            with self._snapshot_lock():
                if self._path_present(target):
                    return self._reuse_existing_snapshot(run_id, target, tar)
                for delay in (0.0, 0.05, 0.1, 0.2, 0.4, 0.8, 1.0):
                    if delay:
                        time.sleep(delay)
                    try:
                        temp_dir.rename(target)
                        break
                    except OSError as exc:
                        if self._path_present(target):
                            return self._reuse_existing_snapshot(run_id, target, tar)
                        # Windows 扫描器可能短暂占用刚解包的目录。
                        if not (
                            isinstance(exc, PermissionError) and getattr(exc, "winerror", None) == 5
                        ):
                            raise
                        last_error = exc
                else:
                    raise last_error
            return target
        finally:
            if tar is not None:
                tar.close()
            archive.unlink(missing_ok=True)
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)

    @staticmethod
    def _archive_problems(tar: tarfile.TarFile | None, target: Path) -> list[dict[str, str]]:
        """逐项核对归档要求的路径、类型和内容；额外本地文件允许存在。"""
        if tar is None:
            return []
        root = target
        resolved_root = root.resolve()
        problems: list[dict[str, str]] = []
        for member in tar.getmembers():
            relative = member.name.replace("\\", "/")
            relative = relative.removeprefix("./").rstrip("/")
            if not relative:
                continue
            if SnapshotManager._has_reparse_component(root, relative):
                problems.append({"path": relative, "reason": "type_mismatch"})
                continue
            candidate = root / relative
            if not candidate.resolve().is_relative_to(resolved_root):
                problems.append({"path": relative, "reason": "type_mismatch"})
                continue
            if member.isdir():
                if not candidate.is_dir():
                    problems.append({"path": relative, "reason": "type_mismatch"})
                continue
            if not member.isfile():
                problems.append({"path": relative, "reason": "type_mismatch"})
                continue
            if not candidate.exists():
                problems.append({"path": relative, "reason": "missing"})
                continue
            if not candidate.is_file():
                problems.append({"path": relative, "reason": "type_mismatch"})
                continue
            archived = tar.extractfile(member)
            if archived is None or archived.read() != candidate.read_bytes():
                problems.append({"path": relative, "reason": "content_mismatch"})
        return problems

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
        if self.snapshots_dir_unsafe:
            raise ValueError(f"快照根路径不是安全目录: {self.snapshots_dir}")
        snap_path = self._snapshot_path(run_id)
        if snap_path.exists() and not snap_path.is_symlink() and snap_path.is_dir():
            return snap_path
        legacy = self._git_worktrees().get(run_id)
        if legacy is not None and legacy.exists() and not legacy.is_symlink():
            return legacy
        return None

    def get_worktree_snapshot(self, run_id: str) -> Path | None:
        """只返回旧 worktree 快照，避免普通目录绕过归档核对。"""
        if self.snapshots_dir_unsafe:
            raise ValueError(f"快照根路径不是安全目录: {self.snapshots_dir}")
        expected = self._snapshot_path(run_id)
        command_root = self.repo_root if self.repo_root == self.git_root else self.git_root
        legacy = self._git_worktrees(command_root).get(run_id)
        if legacy is not None and legacy.exists() and not legacy.is_symlink():
            if self.repo_root != self.git_root and not self._same_path_identity(legacy, expected):
                return None
            return legacy
        return None
