"""ReplayWorkspace：配方组装、输入校验与输出比对。"""

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from src.control.provenance import path_record
from src.control.replay_workspace import ReplayWorkspace


def _provenance(source: Path, output: Path) -> dict[str, Any]:
    return {
        "mode": "package",
        "app_build": "cellspatio-1+abc",
        "inputs": [path_record(source)],
        "outputs": [path_record(output)],
    }


def test_assemble_writes_recipe_and_redirects_outputs(tmp_path):
    """组装只写 recipe/script，并把输出路径改到复现目录。"""
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene,padj\nG1,0.1\n", encoding="utf-8")
    script = f'write.csv(data.frame(), "{output.as_posix()}")\n'
    workspace = ReplayWorkspace(tmp_path / "analysis", "run-1")

    workspace.assemble(
        script=script,
        params={"input_file": str(source)},
        question="差异表达",
        provenance=_provenance(source, output),
        copy_inputs=False,
    )

    recipe = json.loads(workspace.recipe_path.read_text(encoding="utf-8"))
    assert recipe["run_id"] == "run-1"
    assert recipe["question"] == "差异表达"
    assert str(output) not in workspace.script_path.read_text(encoding="utf-8")
    published_output = (workspace.root / "outputs" / "result.csv").as_posix()
    assert published_output in workspace.script_path.read_text(encoding="utf-8")
    assert ".run-1-" not in workspace.script_path.read_text(encoding="utf-8")
    assert not (workspace.root / "inputs").exists()


def test_copy_inputs_uses_published_paths_in_script_and_recipe(tmp_path: Path) -> None:
    """显式复制输入时，脚本和清单都指向发布后的 inputs。"""
    source = tmp_path / "original counts.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "original result.csv"
    output.write_text("gene,padj\nG1,0.1\n", encoding="utf-8")
    script = f'd <- read.csv("{source}")\nwrite.csv(d, "{output}", row.names=FALSE)\n'
    workspace = ReplayWorkspace(tmp_path / "analysis", "run-1")
    source_before = path_record(source)
    output_before = path_record(output)

    workspace.assemble(
        script=script,
        params={"input_file": str(source)},
        question="差异表达",
        provenance=_provenance(source, output),
        copy_inputs=True,
    )

    published_input = (workspace.root / "inputs" / source.name).as_posix()
    published_output = (workspace.root / "outputs" / output.name).as_posix()
    rendered = workspace.script_path.read_text(encoding="utf-8")
    recipe = json.loads(workspace.recipe_path.read_text(encoding="utf-8"))
    assert published_input in rendered
    assert published_output in rendered
    assert ".run-1-" not in rendered
    assert recipe["copied_inputs"] == [
        {"path": str(workspace.root / "inputs" / source.name), "source": str(source)}
    ]
    assert workspace.verify_copied_inputs(_provenance(source, output)) == []
    assert path_record(source) == source_before
    assert path_record(output) == output_before


def test_verify_copied_inputs_rejects_missing_changed_and_untrusted_manifest(
    tmp_path: Path,
) -> None:
    """实际副本缺失、变化或清单指向工作区外时必须拒绝。"""
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene,padj\nG1,0.1\n", encoding="utf-8")
    provenance = _provenance(source, output)
    workspace = ReplayWorkspace(tmp_path / "analysis", "run-1")
    workspace.assemble(
        script="print('x')",
        params={},
        question="q",
        provenance=provenance,
        copy_inputs=True,
    )
    copied = workspace.root / "inputs" / source.name

    copied.write_text("a,b\n9,9\n", encoding="utf-8")
    assert any("输入副本哈希不一致" in item for item in workspace.verify_copied_inputs(provenance))

    copied.unlink()
    assert any("输入副本缺失" in item for item in workspace.verify_copied_inputs(provenance))

    recipe = json.loads(workspace.recipe_path.read_text(encoding="utf-8"))
    recipe["copied_inputs"][0]["path"] = str(tmp_path / "outside.csv")
    workspace.recipe_path.write_text(json.dumps(recipe), encoding="utf-8")
    assert any(
        "副本清单无法确认工作区位置" in item for item in workspace.verify_copied_inputs(provenance)
    )


def test_verify_copied_inputs_reports_missing_original_sha(tmp_path: Path) -> None:
    """原记录缺少 SHA 时，副本存在也无法确认内容。"""
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene,padj\nG1,0.1\n", encoding="utf-8")
    provenance = _provenance(source, output)
    workspace = ReplayWorkspace(tmp_path / "analysis", "run-1")
    workspace.assemble(
        script="print('x')",
        params={},
        question="q",
        provenance=provenance,
        copy_inputs=True,
    )
    provenance_without_sha = {
        "inputs": [{"path": str(source)}],
        "outputs": provenance["outputs"],
    }

    problems = workspace.verify_copied_inputs(provenance_without_sha)

    assert any("原记录缺少 SHA256" in item for item in problems)


def test_stale_staging_recipe_is_diagnosed(tmp_path: Path) -> None:
    """旧版脚本引用已删除临时目录时给出可定位诊断。"""
    workspace = ReplayWorkspace(tmp_path / "analysis", "run-1")
    workspace.root.mkdir(parents=True)
    stale = workspace.root.parent / ".run-1-deadbeef" / "outputs" / "result.csv"
    workspace.script_path.write_text(f'write.csv(data.frame(), "{stale.as_posix()}")\n')

    issue = workspace.scan_recipe_paths()
    assert issue is not None
    assert issue[0] == "stale_staging_path"
    assert "旧版临时路径配方不可执行" in issue[1]
    assert str(workspace.root) in issue[1]


def test_copy_inputs_rejects_changed_source(tmp_path: Path) -> None:
    """显式复制输入前校验哈希，源文件改动后拒绝组装。"""
    source = tmp_path / "input.csv"
    source.write_text("a,b\n1,2\n", encoding="utf-8")
    output = tmp_path / "result.csv"
    output.write_text("gene,padj\nG1,0.1\n", encoding="utf-8")
    provenance = _provenance(source, output)
    source.write_text("a,b\n9,9\n", encoding="utf-8")
    workspace = ReplayWorkspace(tmp_path / "analysis", "run-1")

    with pytest.raises(ValueError, match="输入哈希不一致"):
        workspace.assemble(
            script="print('x')",
            params={},
            question="q",
            provenance=provenance,
            copy_inputs=True,
        )


def test_compare_outputs_reports_missing_and_mismatch(tmp_path):
    """输出缺失或哈希不一致都要显式返回差异。"""
    output = tmp_path / "result.csv"
    output.write_text("gene,padj\nG1,0.1\n", encoding="utf-8")
    provenance = {"outputs": [path_record(output)]}
    workspace = ReplayWorkspace(tmp_path / "analysis", "run-1")
    workspace.root.mkdir(parents=True)

    assert workspace.compare_outputs(provenance)[0]["reason"] == "missing"
    replay_output = workspace.root / "outputs" / "result.csv"
    replay_output.parent.mkdir()
    replay_output.write_text("changed", encoding="utf-8")
    assert workspace.compare_outputs(provenance)[0]["reason"] == "sha256_mismatch"


def test_assemble_does_not_overwrite_existing_directory(tmp_path: Path) -> None:
    """同名复现目录已存在时直接复用，不覆盖已有文件。"""
    workspace = ReplayWorkspace(tmp_path / "analysis", "run-1")
    workspace.root.mkdir(parents=True)
    (workspace.root / "keep.txt").write_text("keep", encoding="utf-8")

    workspace.assemble(
        script="print('x')",
        params={},
        question="q",
        provenance={},
    )

    assert (workspace.root / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert not workspace.script_path.exists()


def test_assemble_rejects_replays_junction_before_staging(tmp_path: Path) -> None:
    """replays 根为 junction 时，直接组装也必须零外部写入。"""
    if os.name != "nt":
        pytest.skip("Windows junction regression")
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
    workspace = ReplayWorkspace(analysis_root, "run-1")
    try:
        with pytest.raises(ValueError, match="符号链接或 junction"):
            workspace.assemble(
                script="print('x')",
                params={},
                question="q",
                provenance={},
            )
    finally:
        if replays_dir.exists():
            replays_dir.rmdir()

    assert list(outside.iterdir()) == []
