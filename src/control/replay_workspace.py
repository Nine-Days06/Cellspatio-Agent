"""打包模式复现工作区：在会话分析根下组装脚本、配方和输入引用。"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.control.provenance import path_record, sha256_text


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

    def assemble(
        self,
        *,
        script: str,
        params: dict[str, Any],
        question: str,
        provenance: dict[str, Any],
        copy_inputs: bool = False,
    ) -> Path:
        """幂等组装复现目录；已有目录直接返回。"""
        if self.root.exists():
            return self.root
        self.root.parent.mkdir(parents=True, exist_ok=True)
        temp = self.root.parent / f".{self.run_id}-{uuid.uuid4().hex}"
        temp.mkdir()
        try:
            copied = self._copy_inputs(temp, provenance) if copy_inputs else []
            rendered = self._rewrite_script(script, temp, provenance)
            (temp / "script.R").write_text(rendered, encoding="utf-8")
            recipe = {
                "run_id": self.run_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "question": question,
                "params": params,
                "provenance": provenance,
                "script_sha256": sha256_text(script),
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
            copied.append({"path": str(destination), "source": str(source)})
        return copied

    def _rewrite_script(self, script: str, temp: Path, provenance: dict[str, Any]) -> str:
        """把脚本里的原输入/输出路径改到复现目录，避免覆盖原始产物。"""
        replacements: dict[str, str] = {}
        if provenance.get("outputs"):
            (temp / "outputs").mkdir(exist_ok=True)
        for record in provenance.get("outputs") or []:
            raw = record.get("path")
            if raw:
                target = temp / "outputs" / Path(str(raw)).name
                replacements[str(raw)] = str(target)
                if "entries" in record:
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
        if (temp / "inputs").is_dir():
            for record in provenance.get("inputs") or []:
                raw = record.get("path")
                if raw:
                    replacements[str(raw)] = str(temp / "inputs" / Path(str(raw)).name)
        for old in sorted(replacements, key=len, reverse=True):
            new = replacements[old]
            for source, target in (
                (old, new),
                (old.replace("\\", "\\\\"), new.replace("\\", "\\\\")),
                (Path(old).as_posix(), Path(new).as_posix()),
            ):
                script = script.replace(source, target)
        return script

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
