"""ReplayWorkspace：配方组装、输入校验与输出比对。"""

import json

import pytest

from src.control.provenance import path_record
from src.control.replay_workspace import ReplayWorkspace


def _provenance(source, output):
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
    assert "outputs/result.csv" in workspace.script_path.read_text(encoding="utf-8")
    assert not (workspace.root / "inputs").exists()


def test_copy_inputs_rejects_changed_source(tmp_path):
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


def test_assemble_does_not_overwrite_existing_directory(tmp_path):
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
