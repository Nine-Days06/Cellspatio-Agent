"""打包模式复现工作区：在会话分析根下组装脚本、配方和输入引用。"""

from __future__ import annotations

import json
import logging
import os
import shutil
import stat
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.control.provenance import path_record, sha256_text

logger = logging.getLogger(__name__)


def _normalized_path(path: Path) -> str:
    """按 Windows 大小写和路径拼写归一化，不解析链接目标。"""
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _is_reparse_point(path: Path) -> bool:
    """判断路径是否为符号链接或 junction；无法判断时按危险路径处理。"""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("无法检查路径是否为链接: %s: %s", path, exc)
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & reparse_flag)


def _path_contains_reparse_point(path: Path, base: Path) -> bool:
    """检查从工作区根到目标路径的每一段，避免通过上层链接离开工作区。"""
    try:
        relative = path.relative_to(base)
    except ValueError:
        return True
    current = base
    for part in relative.parts:
        current = current / part
        if _is_reparse_point(current):
            return True
    return False


def _tree_contains_reparse_point(path: Path) -> bool:
    """递归检查目录内是否存在链接；出错时按危险路径处理。"""
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                child = Path(entry.path)
                if _is_reparse_point(child):
                    return True
                if entry.is_dir(follow_symlinks=False) and _tree_contains_reparse_point(child):
                    return True
    except OSError as exc:
        logger.warning("无法检查副本目录是否为链接: %s: %s", path, exc)
        return True
    return False


class ReplayWorkspace:
    """管理 `<analysis_root>/replays/<run_id>/`；已有目录不覆盖。"""

    def __init__(self, analysis_root: Path | str, run_id: str):
        if (
            not run_id
            or run_id in {".", ".."}
            or "/" in run_id
            or "\\" in run_id
            or Path(run_id).is_absolute()
        ):
            raise ValueError(f"run_id 不能包含路径分隔符: {run_id!r}")
        self.analysis_root = Path(analysis_root).resolve()
        self.run_id = run_id
        self.root = self.analysis_root / "replays" / run_id

    @property
    def script_path(self) -> Path:
        return self.root / "script.R"

    @property
    def recipe_path(self) -> Path:
        return self.root / "recipe.json"

    def exists(self) -> bool:
        return self.script_path.is_file()

    def workspace_boundary_problem(self, provenance: dict[str, Any] | None = None) -> str | None:
        """检查复现目录和输出目标是否仍位于分析根内，不读取目标内容。"""
        if _path_contains_reparse_point(self.root, self.analysis_root):
            return f"复现目录不能是符号链接或 junction: {self.root}"
        outputs_dir = self.root / "outputs"
        if _path_contains_reparse_point(outputs_dir, self.analysis_root):
            return f"复现输出目录不能是符号链接或 junction: {outputs_dir}"
        for record in (provenance or {}).get("outputs") or []:
            if not isinstance(record, dict):
                return "输出记录格式无效"
            raw = record.get("path")
            if not raw:
                continue
            name = Path(str(raw)).name
            if not name or name in {".", ".."}:
                return f"输出记录缺少有效文件名: {raw}"
            target = outputs_dir / name
            if _path_contains_reparse_point(target, self.analysis_root):
                return f"输出目标不能是符号链接或 junction: {target}"
        return None

    def assemble(
        self,
        *,
        script: str,
        params: dict[str, Any],
        question: str,
        provenance: dict[str, Any],
        copy_inputs: bool = False,
        authoritative_script: bool = False,
    ) -> Path:
        """幂等组装复现目录；已有目录直接返回。"""
        boundary_problem = self.workspace_boundary_problem(provenance)
        if boundary_problem:
            raise ValueError(boundary_problem)
        if self.root.exists():
            return self.root
        self.root.parent.mkdir(parents=True, exist_ok=True)
        temp = self.root.parent / f".{self.run_id}-{uuid.uuid4().hex}"
        temp.mkdir()
        try:
            copied = self._copy_inputs(temp, provenance) if copy_inputs else []
            rendered = self._rewrite_script(script, temp, provenance)
            (temp / "script.R").write_text(rendered, encoding="utf-8", newline="")
            script_sha256 = sha256_text(script)
            recipe_provenance = deepcopy(provenance)
            if authoritative_script:
                recipe_provenance["script_sha256"] = script_sha256
            recipe = {
                "run_id": self.run_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "question": question,
                "params": params,
                "provenance": recipe_provenance,
                "script_sha256": script_sha256,
                "copied_inputs": copied,
            }
            (temp / "recipe.json").write_text(
                json.dumps(recipe, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            if self.root.exists():  # 并发请求已创建同一目录：不覆盖
                return self.root
            try:
                os.replace(temp, self.root)
            except OSError:  # Windows 上目录改名偶尔被扫描程序短暂占用
                if not self.root.exists():
                    shutil.copytree(temp, self.root)
            return self.root
        finally:
            if temp.exists():
                shutil.rmtree(temp, ignore_errors=True)

    def _copy_inputs(self, temp: Path, provenance: dict[str, Any]) -> list[dict[str, Any]]:
        """显式要求时才复制输入；缺失或哈希不一致直接报错。"""
        target = temp / "inputs"
        target.mkdir()
        copied = []
        for record in provenance.get("inputs") or []:
            source = Path(str(record.get("path") or ""))
            if not source.exists():
                raise ValueError(f"输入缺失: {source}")
            if record.get("sha256"):
                current = path_record(source)
                if current.get("sha256") != record["sha256"]:
                    raise ValueError(f"输入哈希不一致: {source}")
            destination = target / source.name
            if source.is_dir():
                shutil.copytree(source, destination)
            else:
                shutil.copy2(source, destination)
            copied.append({"path": str(self.root / "inputs" / source.name), "source": str(source)})
        return copied

    def _rewrite_script(self, script: str, temp: Path, provenance: dict[str, Any]) -> str:
        """把脚本路径改到发布后的复现目录；staging 只负责实际写入。"""
        if provenance.get("outputs"):
            (temp / "outputs").mkdir(exist_ok=True)
        for record in provenance.get("outputs") or []:
            raw = record.get("path")
            if raw:
                staging_target = temp / "outputs" / Path(str(raw)).name
                if "entries" in record:
                    staging_target.mkdir(parents=True, exist_ok=True)
                else:
                    staging_target.parent.mkdir(parents=True, exist_ok=True)
        return self._render_script(
            script,
            provenance,
            copy_inputs=(temp / "inputs").is_dir(),
        )

    def _render_script(
        self,
        script: str,
        provenance: dict[str, Any],
        *,
        copy_inputs: bool,
    ) -> str:
        """按原记录和发布目录渲染脚本，不产生文件系统副作用。"""
        replacements: dict[str, str] = {}
        for record in provenance.get("outputs") or []:
            raw = record.get("path")
            if raw:
                published_target = self.root / "outputs" / Path(str(raw)).name
                replacements[str(raw)] = published_target.as_posix()
        if copy_inputs:
            for record in provenance.get("inputs") or []:
                raw = record.get("path")
                if raw:
                    published_target = self.root / "inputs" / Path(str(raw)).name
                    replacements[str(raw)] = published_target.as_posix()
        for old in sorted(replacements, key=len, reverse=True):
            new = replacements[old]
            for source, target in (
                (old, new),
                (old.replace("\\", "\\\\"), new),
                (Path(old).as_posix(), new),
            ):
                script = script.replace(source, target)
        return script

    def verify_script_identity(
        self,
        script: str,
        provenance: dict[str, Any],
    ) -> list[str]:
        """独立重渲染成功脚本，并核对实际 script.R 与配方声明。"""
        if _path_contains_reparse_point(self.root, self.analysis_root):
            return [f"复现目录不能是符号链接或 junction: {self.root}"]
        if _is_reparse_point(self.script_path):
            return [f"复现脚本不能是符号链接或 junction: {self.script_path}"]
        if _is_reparse_point(self.recipe_path):
            return [f"配方清单不能是符号链接或 junction: {self.recipe_path}"]
        try:
            recipe = json.loads(self.recipe_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            logger.warning("配方清单读取失败: %s: %s", self.recipe_path, exc)
            return [f"配方清单读取失败，未执行: {self.recipe_path}: {exc}"]
        if not isinstance(recipe, dict):
            return [f"配方清单顶层必须是对象: {self.recipe_path}"]
        copied_inputs = recipe.get("copied_inputs")
        if copied_inputs is not None and not isinstance(copied_inputs, list):
            return [f"副本清单格式无效: {self.recipe_path}"]
        try:
            actual = self.script_path.read_bytes()
        except FileNotFoundError:
            return [f"复现脚本缺失: {self.script_path}"]
        except OSError as exc:
            logger.warning("复现脚本读取失败: %s: %s", self.script_path, exc)
            return [f"复现脚本读取失败: {self.script_path}: {exc}"]
        expected = self._render_script(
            script,
            provenance,
            copy_inputs=bool(copied_inputs),
        )
        expected_bytes = expected.encode("utf-8")
        legacy_text_mode_bytes = expected.replace("\n", os.linesep).encode("utf-8")
        if actual not in {expected_bytes, legacy_text_mode_bytes}:
            return [
                "复现脚本与运行记录不一致，未执行；"
                "请用 --analysis-root 指定新的分析根重新组装，以保留现有复现目录"
            ]
        source_sha256 = sha256_text(script)
        declared = recipe.get("script_sha256")
        if declared != source_sha256:
            return [
                "复现脚本与运行记录不一致: 实际 script.R 与配方声明的脚本哈希不符，未执行；"
                "请用 --analysis-root 指定新的分析根重新组装，以保留现有复现目录"
            ]
        recipe_provenance = recipe.get("provenance")
        if not isinstance(recipe_provenance, dict):
            return [f"配方溯源必须是对象: {self.recipe_path}"]
        if recipe_provenance.get("script_sha256") != source_sha256:
            return [
                "复现脚本与运行记录不一致: 实际 script.R 与配方溯源脚本哈希不符，未执行；"
                "请用 --analysis-root 指定新的分析根重新组装，以保留现有复现目录"
            ]
        return []

    def verify_inputs(self, provenance: dict[str, Any]) -> list[str]:
        """返回缺失或哈希不一致的输入说明。"""
        problems = []
        for record in provenance.get("inputs") or []:
            path = Path(str(record.get("path") or ""))
            if not path.exists():
                problems.append(f"输入缺失: {path}")
                continue
            if record.get("sha256"):
                if path_record(path).get("sha256") != record["sha256"]:
                    problems.append(f"输入哈希不一致: {path}")
        return problems

    def verify_copied_inputs(self, provenance: dict[str, Any]) -> list[str]:
        """校验配方实际读取的副本；位置只从工作区和原输入记录推导。"""
        if _path_contains_reparse_point(self.root, self.analysis_root):
            return [f"复现目录不能是符号链接或 junction: {self.root}"]
        if _is_reparse_point(self.recipe_path):
            return [f"配方清单不能是符号链接或 junction: {self.recipe_path}"]
        try:
            recipe = json.loads(self.recipe_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return [f"配方清单缺失: {self.recipe_path}"]
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            logger.warning("配方清单读取失败: %s: %s", self.recipe_path, exc)
            return [f"配方清单无法读取: {self.recipe_path}: {exc}"]
        if not isinstance(recipe, dict):
            return [f"配方清单顶层必须是对象: {self.recipe_path}"]
        if "copied_inputs" not in recipe:
            copied: list[Any] = []
        elif not isinstance(recipe["copied_inputs"], list):
            return [f"副本清单格式无效: {self.recipe_path}"]
        else:
            copied = recipe["copied_inputs"]
        if not copied:
            if self._script_uses_published_inputs(provenance):
                return [f"副本清单为空或缺失，但脚本引用了工作区副本: {self.recipe_path}"]
            if self._published_inputs_exist(provenance):
                return [f"副本清单为空或缺失，但工作区存在副本: {self.recipe_path}"]
            return []
        if any(not isinstance(item, dict) for item in copied):
            return [f"副本清单条目格式无效: {self.recipe_path}"]
        inputs = provenance.get("inputs") or []
        if len(copied) != len(inputs):
            return [f"副本清单与输入记录数量不一致: {self.recipe_path}"]
        inputs_dir = self.root / "inputs"
        if _path_contains_reparse_point(inputs_dir, self.analysis_root):
            return [f"副本目录不能是符号链接或 junction: {inputs_dir}"]

        problems = []
        for record in inputs:
            source = Path(str(record.get("path") or ""))
            if not source.name:
                problems.append(f"原输入记录缺少文件名: {source}")
                continue
            expected = inputs_dir / source.name
            matches = []
            for item in copied:
                manifest_source = Path(str(item.get("source") or ""))
                if _normalized_path(manifest_source) == _normalized_path(source):
                    matches.append(item)
            if len(matches) != 1:
                problems.append(f"副本清单无法确认工作区位置: {source}")
                continue
            manifest_path = Path(str(matches[0].get("path") or ""))
            if not manifest_path.is_absolute() or _normalized_path(
                manifest_path
            ) != _normalized_path(expected):
                problems.append(f"副本清单无法确认工作区位置: {manifest_path}")
                continue
            if _is_reparse_point(expected) or (
                expected.is_dir() and _tree_contains_reparse_point(expected)
            ):
                problems.append(f"输入副本不能是符号链接或 junction: {expected}")
                continue
            if not expected.exists():
                problems.append(f"输入副本缺失: {expected}")
                continue
            if not record.get("sha256"):
                problems.append(f"输入副本无法验证哈希，原记录缺少 SHA256: {expected}")
                continue
            if path_record(expected).get("sha256") != record["sha256"]:
                problems.append(f"输入副本哈希不一致: {expected}")
        return problems

    def _script_uses_published_inputs(self, provenance: dict[str, Any]) -> bool:
        """按产品登记路径判断脚本是否引用工作区副本。"""
        if _is_reparse_point(self.script_path):
            return True
        try:
            text = self.script_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return True
        except (OSError, UnicodeError) as exc:
            logger.warning("复现脚本读取失败: %s: %s", self.script_path, exc)
            return True
        normalized = text.replace("\\\\", "\\").replace("\\", "/").casefold()
        for record in provenance.get("inputs") or []:
            name = Path(str(record.get("path") or "")).name
            if name and f"{self.root.as_posix()}/inputs/{name}".casefold() in normalized:
                return True
        return False

    def _published_inputs_exist(self, provenance: dict[str, Any]) -> bool:
        """判断工作区是否已有产品登记的正式输入副本。"""
        inputs_dir = self.root / "inputs"
        if _path_contains_reparse_point(inputs_dir, self.analysis_root):
            return True
        if not inputs_dir.is_dir():
            return False
        for record in provenance.get("inputs") or []:
            name = Path(str(record.get("path") or "")).name
            if name:
                candidate = inputs_dir / name
                if _is_reparse_point(candidate) or candidate.exists():
                    return True
        return False

    def scan_recipe_paths(self) -> tuple[str, str] | None:
        """扫描旧版 staging 引用；用错误码区分失效路径和读取失败。"""
        boundary_problem = self.workspace_boundary_problem()
        if boundary_problem:
            return (
                "unsafe_workspace_path",
                boundary_problem,
            )
        token = (self.root.parent / f".{self.run_id}-").as_posix().casefold()
        for path in (self.script_path, self.recipe_path):
            if _is_reparse_point(path):
                return (
                    "unsafe_workspace_path",
                    f"复现配方不能是符号链接或 junction: {path}",
                )
            try:
                text = path.read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            except (OSError, UnicodeError) as exc:
                logger.warning("复现配方读取失败: %s: %s", path, exc)
                return ("recipe_read_failed", f"复现配方读取失败: {path}: {exc}")
            normalized = text.replace("\\\\", "\\").replace("\\", "/").casefold()
            if token in normalized:
                return (
                    "stale_staging_path",
                    f"旧版临时路径配方不可执行: {self.root}；"
                    "请用 --analysis-root 指定新的分析根重新组装，以保留现有复现目录",
                )
        return None

    def compare_outputs(self, provenance: dict[str, Any]) -> list[dict[str, Any]]:
        """对比复现目录输出与记录哈希，返回差异列表。"""
        differences = []
        for record in provenance.get("outputs") or []:
            raw = record.get("path")
            if not raw:
                continue
            candidate = self.root / "outputs" / Path(str(raw)).name
            if not candidate.exists():
                differences.append({"path": str(candidate), "reason": "missing"})
                continue
            current = path_record(candidate)
            if record.get("sha256") and current.get("sha256") != record["sha256"]:
                differences.append(
                    {
                        "path": str(candidate),
                        "reason": "sha256_mismatch",
                        "expected": record.get("sha256"),
                        "actual": current.get("sha256"),
                    }
                )
        return differences
