"""CLI: python -m src.cli.snapshot audit|prune [--apply]"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

from src.control.snapshot_manager import SnapshotManager


def _replay_roots(repo_root: Path, extra: list[str]) -> list[Path]:
    """找出 package 模式产生 replays/ 的分析根，避免全盘递归。"""
    if extra:
        roots = []
        for item in extra:
            path = Path(item)
            roots.append(path / "replays" if (path / "replays").is_dir() else path)
        return roots
    data = repo_root / "data"
    patterns = (
        "analysis/replays",
        "projects/*/analysis/replays",
        "workspaces/*/analysis/replays",
        "workspaces/*/projects/*/analysis/replays",
    )
    return [path for pattern in patterns for path in data.glob(pattern) if path.is_dir()]


def _dir_size(path: Path) -> int:
    """递归统计普通文件大小；符号链接不跟随。"""
    total = 0
    for item in path.rglob("*"):
        if item.is_file() and not item.is_symlink():
            total += item.stat().st_size
    return total


def _has_record(wrroc_dir: Path, run_id: str) -> bool:
    return (wrroc_dir / run_id / "workflow.json").is_file()


def _collect(repo_root: Path, analysis_roots: list[str], wrroc_dir: Path) -> list[dict[str, Any]]:
    """汇总 Git 快照与 package replay 目录。"""
    entries: list[dict[str, Any]] = []
    for entry in SnapshotManager(repo_root).audit_entries():
        run_id = str(entry["run_id"])
        entries.append(
            {
                "run_id": run_id,
                "source": "snapshot",
                "kind": entry["kind"],
                "path": entry["path"],
                "orphan": not _has_record(wrroc_dir, run_id),
            }
        )
    for root in _replay_roots(repo_root, analysis_roots):
        if not root.is_dir():
            continue
        for replay in sorted(root.iterdir()):
            if not replay.is_dir() or replay.is_symlink():
                continue
            entries.append(
                {
                    "run_id": replay.name,
                    "source": "replay",
                    "kind": "directory",
                    "path": str(replay),
                    "orphan": not _has_record(wrroc_dir, replay.name),
                }
            )
    return entries


def _delete(entry: dict[str, Any], repo_root: Path) -> bool:
    if entry["source"] == "snapshot":
        return SnapshotManager(repo_root).delete_snapshot(entry["run_id"])
    path = Path(entry["path"])
    if not path.is_dir() or path.is_symlink():
        return False
    shutil.rmtree(path)
    return True


def _audit(args: argparse.Namespace) -> dict[str, Any]:
    repo_root = Path(args.repo).resolve()
    wrroc_dir = Path(args.wrroc)
    if not wrroc_dir.is_absolute():
        wrroc_dir = repo_root / wrroc_dir
    entries = _collect(repo_root, args.analysis_root, wrroc_dir)
    if args.size:
        for entry in entries:
            path = entry["path"]
            entry["size"] = _dir_size(Path(path)) if path and Path(path).is_dir() else 0
    return {"status": "ok", "entries": entries}


def _prune(args: argparse.Namespace) -> dict[str, Any]:
    repo_root = Path(args.repo).resolve()
    wrroc_dir = Path(args.wrroc)
    if not wrroc_dir.is_absolute():
        wrroc_dir = repo_root / wrroc_dir
    entries = _collect(repo_root, args.analysis_root, wrroc_dir)
    wanted = set(args.run_id or [])
    candidates = [
        entry
        for entry in entries
        if (entry["run_id"] in wanted or (args.orphans and entry["orphan"]))
    ]
    if not wanted and not args.orphans:
        raise ValueError("prune 需要 --orphans 或显式 --run-id")
    deleted = []
    if args.apply:
        for entry in candidates:
            if _delete(entry, repo_root):
                deleted.append({**entry, "deleted": True})
    return {
        "status": "ok",
        "apply": bool(args.apply),
        "candidates": candidates,
        "deleted": deleted,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="盘点或清理运行快照与 package replay")
    parser.add_argument("action", choices=("audit", "prune"))
    parser.add_argument("--repo", default=".", help="仓库根（默认当前目录）")
    parser.add_argument("--wrroc", default=".wrroc", help="WRROC 记录目录")
    parser.add_argument(
        "--analysis-root",
        action="append",
        default=[],
        help="分析根，可重复；默认自动发现 data 下 replays",
    )
    parser.add_argument("--size", action="store_true", help="递归统计目录大小")
    parser.add_argument("--apply", action="store_true", help="真正删除（默认 dry-run）")
    parser.add_argument("--orphans", action="store_true", help="只处理无 WRROC 记录的条目")
    parser.add_argument("--run-id", action="append", default=[], help="显式 run_id，可重复")
    args = parser.parse_args(argv)

    try:
        result = _audit(args) if args.action == "audit" else _prune(args)
    except (OSError, ValueError) as exc:
        result = {"status": "error", "message": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
