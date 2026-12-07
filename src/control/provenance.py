"""运行溯源：构建信息、Git 状态、环境指纹与文件哈希。"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BUILD_INFO_NAME = "build-info.json"
_KEY_PACKAGES = ("Seurat", "presto", "Matrix", "uwot", "RcppAnnoy", "igraph", "jsonlite")
_ENV_CACHE: dict[str, dict[str, Any]] = {}


def project_root() -> Path:
    """源码/打包应用根目录（src 的上一级）。"""
    return Path(__file__).resolve().parents[2]


def read_build_info(base_dir: Path | str | None = None) -> dict[str, Any] | None:
    """读取打包构建信息；缺失或损坏时返回 None。"""
    path = Path(base_dir or project_root()) / BUILD_INFO_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _git(repo_root: Path | str, *args: str) -> subprocess.CompletedProcess[str] | None:
    """执行只读 Git 命令；仓库不可用时返回 None。"""
    try:
        return subprocess.run(
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def git_state(repo_root: Path | str) -> dict[str, Any]:
    """返回 commit/dirty；Git 不可用时记录原因而不抛错。"""
    head = _git(repo_root, "rev-parse", "HEAD")
    if head is None or head.returncode != 0:
        reason = (
            head.stderr.strip() if head is not None else "git unavailable"
        ) or "not a git repository"
        return {"commit": None, "dirty": None, "reason": reason}
    status = _git(repo_root, "status", "--porcelain")
    dirty = bool(status.stdout.strip()) if status is not None and status.returncode == 0 else None
    return {"commit": head.stdout.strip() or None, "dirty": dirty}


def mode_and_build(
    repo_root: Path | str, build_info: dict[str, Any] | None = None
) -> tuple[str, str, str | None]:
    """返回 (mode, app_build, app_version)。构建信息优先，其次 Git，最后记为未知包。"""
    info = build_info if build_info is not None else read_build_info()
    if info:
        return "package", str(info.get("app_build") or "unknown"), info.get("app_version")
    if git_state(repo_root).get("commit"):
        return "git", "dev", None
    return "package", "unknown", None


def sha256_text(text: str) -> str:
    """计算文本的 SHA-256。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    """流式计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _enum_value(value: Any) -> str | None:
    """把步骤中的字符串枚举归一化为普通字符串。"""
    raw = getattr(value, "value", value)
    return raw if isinstance(raw, str) else None


def successful_step_script(run: Any) -> str | None:
    """动态运行整体成功时，返回最后一个成功分析步骤的实际脚本。"""
    meta = getattr(run, "meta", None) or {}
    dynamic = meta.get("dynamic_script") or {}
    if dynamic.get("status") != "success":
        return None
    execution_result = meta.get("execution_result")
    if isinstance(execution_result, dict):
        overall_status = _enum_value(execution_result.get("status"))
        if overall_status is not None and overall_status != "success":
            return None
    for step in reversed(getattr(run, "steps", None) or []):
        output = getattr(step, "output", None)
        if _enum_value(getattr(output, "status", None)) != "success":
            continue
        if _enum_value(getattr(step, "step_type", None)) != "analysis":
            continue
        if getattr(step, "tool", None) != "Rscript":
            continue
        params = getattr(step, "params", None) or {}
        script = params.get("script")
        if isinstance(script, str) and script:
            return script
    return None


def script_for_run(
    run: Any,
    *,
    include_registered_script: bool = False,
) -> str | None:
    """按成功步骤、准备稿、胶囊和调用方允许的登记脚本取复现脚本。"""
    script = successful_step_script(run)
    if script:
        return script
    dynamic = (getattr(run, "meta", None) or {}).get("dynamic_script") or {}
    script = dynamic.get("script")
    if isinstance(script, str) and script:
        return script
    for output in getattr(run, "outputs", None) or []:
        path = Path(str(getattr(output, "path", "")))
        if getattr(output, "name", None) == "capsule":
            script_path = path / "script.R"
        elif include_registered_script and path.name == "script.R":
            script_path = path
        else:
            continue
        if script_path.is_file():
            return script_path.read_text(encoding="utf-8")
    return None


def _safe_files(root: Path) -> list[Path]:
    """列出目录内普通文件；跳过符号链接及其后代。"""
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
            continue
        if path.is_file():
            files.append(path)
    return files


def path_record(path: Path | str) -> dict[str, Any]:
    """记录单文件或目录的路径、大小和 SHA-256。"""
    target = Path(path)
    if target.is_symlink():
        return {"path": str(target), "sha256": None, "size": None, "error": "symlink"}
    if not target.exists():
        return {"path": str(target), "sha256": None, "size": None, "missing": True}
    if target.is_file():
        return {
            "path": str(target),
            "sha256": sha256_file(target),
            "size": target.stat().st_size,
        }
    if not target.is_dir():
        return {"path": str(target), "sha256": None, "size": None, "error": "unsupported"}
    digest = hashlib.sha256()
    total = 0
    files = _safe_files(target)
    for item in files:
        relative = item.relative_to(target).as_posix()
        size = item.stat().st_size
        line = f"{relative}\0{sha256_file(item)}\0{size}\n"
        digest.update(line.encode("utf-8"))
        total += size
    return {
        "path": str(target),
        "sha256": digest.hexdigest(),
        "size": total,
        "entries": len(files),
    }


def _rscript() -> str | None:
    """定位 Rscript；不存在时返回 None。"""
    r_home = os.environ.get("R_HOME", "").strip()
    name = "Rscript.exe" if os.name == "nt" else "Rscript"
    if r_home:
        candidate = Path(r_home) / "bin" / name
        if candidate.is_file():
            return str(candidate)
    return shutil.which("Rscript")


def env_fingerprint(
    build_info: dict[str, Any] | None = None, rscript: str | None = None
) -> dict[str, Any]:
    """Python/R/关键包版本；源码模式首次计算后缓存。"""
    if build_info and isinstance(build_info.get("env"), dict):
        return deepcopy(build_info["env"])
    if "default" in _ENV_CACHE:
        return deepcopy(_ENV_CACHE["default"])
    env: dict[str, Any] = {
        "python": platform.python_version(),
        "r": None,
        "packages": {},
    }
    executable = rscript or _rscript()
    if executable:
        packages = ",".join(f'"{name}"' for name in _KEY_PACKAGES)
        code = (
            'cat(getRversion(), "\\n"); '
            f'for (p in c({packages})) cat(p, "=", '
            'tryCatch(as.character(packageVersion(p)), error=function(e) ""), '
            '"\\n", sep="")'
        )
        try:
            completed = subprocess.run(
                [executable, "-e", code],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            completed = None
        if completed is not None and completed.returncode == 0:
            lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
            if lines:
                env["r"] = lines[0]
                for line in lines[1:]:
                    name, _, version = line.partition("=")
                    if name and version:
                        env["packages"][name] = version
    _ENV_CACHE["default"] = deepcopy(env)
    return env


def capture_provenance(
    *,
    script: str | None = None,
    inputs: list[str | Path] | None = None,
    outputs: list[str | Path] | None = None,
    repo_root: Path | str | None = None,
    build_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """生成一次运行的溯源摘要。"""
    repo = Path(repo_root or Path.cwd())
    info = build_info if build_info is not None else read_build_info()
    mode, app_build, app_version = mode_and_build(repo, info)
    record: dict[str, Any] = {
        "mode": mode,
        "app_build": app_build,
        "app_version": app_version,
        "commit": None,
        "dirty": None,
        "script_sha256": sha256_text(script) if script else None,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "env": env_fingerprint(info),
        "inputs": [path_record(item) for item in (inputs or [])],
        "outputs": [path_record(item) for item in (outputs or [])],
    }
    if mode == "git":
        git = git_state(repo)
        record["commit"] = git.get("commit")
        record["dirty"] = git.get("dirty")
        if git.get("reason"):
            record["git_error"] = git["reason"]
    return record
