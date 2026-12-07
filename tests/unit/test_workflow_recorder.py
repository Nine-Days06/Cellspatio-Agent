"""WorkflowRecorder 行为测试。"""

import json
from types import SimpleNamespace

import pytest

from src.control.provenance import sha256_text
from src.control.workflow_recorder import WorkflowRecorder
from src.schemas.workflow import (
    IntentRecord,
    ParameterRecord,
)


def test_output_paths_excludes_capsule_metadata(tmp_path):
    """复现对比只取分析输出，不把胶囊里的元数据当成脚本输出。"""
    capsule = tmp_path / "capsule"
    output = tmp_path / "de.csv"
    execution = SimpleNamespace(
        outputs=[
            SimpleNamespace(name="capsule", path=str(capsule), type="other"),
            SimpleNamespace(name="meta.json", path=str(capsule / "meta.json"), type="json"),
            SimpleNamespace(name="de.csv", path=str(output), type="csv"),
        ],
        meta={"execution_result": {"results": {"output_file": str(output)}}},
    )

    assert WorkflowRecorder._output_paths(execution) == [str(output)]


def test_script_for_provenance_reads_registered_script(tmp_path):
    """固定阶段把 script.R 登记为产物时，也能采集脚本哈希。"""
    script = tmp_path / "script.R"
    script.write_text("print('qc')", encoding="utf-8")
    execution = SimpleNamespace(
        meta={},
        outputs=[SimpleNamespace(name="script.R", path=str(script))],
    )

    assert WorkflowRecorder._script_for_provenance(execution) == "print('qc')"


@pytest.mark.parametrize("analysis_type", ["differential_expression", "spatial"])
@pytest.mark.parametrize("mode", ["package", "git"])
def test_script_for_provenance_prefers_successful_dynamic_step(analysis_type, mode):
    """Git 与打包动态运行成功时，实际脚本都取登记成功步骤。"""
    execution = SimpleNamespace(
        meta={
            "provenance": {"mode": mode},
            "dynamic_script": {
                "status": "success",
                "script": "print('approved')",
            },
        },
        steps=[
            SimpleNamespace(
                step_type="analysis",
                tool="Rscript",
                params={"script": "print('failed')"},
                output=SimpleNamespace(status="error"),
            ),
            SimpleNamespace(
                step_type="analysis",
                tool="Rscript",
                params={"script": "print('actual success')"},
                output=SimpleNamespace(status="success"),
            ),
        ],
        outputs=[],
    )

    assert analysis_type
    assert WorkflowRecorder._script_for_provenance(execution) == "print('actual success')"


def test_script_for_provenance_keeps_approval_when_dynamic_run_failed():
    """动态运行整体失败时，不把局部成功步骤误当权威脚本。"""
    execution = SimpleNamespace(
        meta={
            "provenance": {"mode": "package"},
            "dynamic_script": {
                "status": "failed",
                "script": "print('approved')",
            },
        },
        steps=[
            SimpleNamespace(
                step_type="analysis",
                tool="Rscript",
                params={"script": "print('actual success')"},
                output=SimpleNamespace(status="success"),
            ),
        ],
        outputs=[],
    )

    assert WorkflowRecorder._script_for_provenance(execution) == "print('approved')"


def test_script_for_provenance_ignores_step_when_execution_result_failed():
    """动态标记和局部步骤成功，但整体结果明确失败时仍保留审批稿。"""
    execution = SimpleNamespace(
        meta={
            "provenance": {"mode": "package"},
            "dynamic_script": {
                "status": "success",
                "script": "print('approved')",
            },
            "execution_result": {"status": "error"},
        },
        steps=[
            SimpleNamespace(
                step_type="analysis",
                tool="Rscript",
                params={"script": "print('actual success')"},
                output=SimpleNamespace(status="success"),
            ),
        ],
        outputs=[],
    )

    assert WorkflowRecorder._script_for_provenance(execution) == "print('approved')"


def _make_intent() -> "IntentRecord":
    from src.schemas.workflow import IntentRecord

    return IntentRecord(
        type="analysis",
        analysis_type="differential_expression",
        original_input="分析差异表达基因",
        confidence=1.0,
    )


def _make_params() -> "ParameterRecord":
    from src.schemas.workflow import ParameterRecord

    return ParameterRecord(
        input_files=["data/counts.csv"],
        genes=["TP53"],
    )


def test_recorder_start_execution_creates_record():
    """start_execution 创建 WorkflowExecution 记录。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
            "confidence": 1.0,
        },
        parameters={"input_files": ["data.csv"]},
        user_input="测试输入",
        context={"history": []},
    )
    assert run_id is not None
    record = recorder.get_record(run_id)
    assert record is not None
    assert record.run_id == run_id
    assert record.intent.type.value == "analysis"
    assert record.intent.analysis_type.value == "differential_expression"
    assert record.parameters.input_files == ["data.csv"]
    assert record.steps == []


def test_recorder_rejects_unsafe_run_id():
    """显式 run_id 不能把记录带出 .wrroc 或 snapshots 目录。"""
    recorder = WorkflowRecorder()
    for run_id in ("../outside", "a/b", "a\\b", "/abs"):
        with pytest.raises(ValueError):
            recorder.start_execution(
                intent={"type": "general", "original_input": "hi"},
                parameters={},
                user_input="hi",
                context={},
                run_id=run_id,
            )


@pytest.mark.parametrize(
    ("intent", "expected_type", "expected_analysis"),
    [
        ({"type": "ambiguous", "original_input": "TP53"}, "ambiguous", None),
    ],
)
def test_recorder_accepts_parser_intents(intent, expected_type, expected_analysis):
    """解析器可返回 ambiguous/visualization，记录阶段不能因此崩溃。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent=intent,
        parameters={},
        user_input=intent["original_input"],
        context={},
    )
    record = recorder.get_record(run_id)
    assert record is not None
    assert record.intent.type.value == expected_type
    assert record.intent.analysis_type == expected_analysis


def test_recorder_records_intent():
    """record_intent 更新 intent 字段。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={"type": "general", "original_input": "hi"},
        parameters={},
        user_input="hi",
        context={},
    )
    recorder.record_intent(
        run_id,
        intent_type="analysis",
        analysis_type="differential_expression",
        original_input="分析差异表达",
        confidence=0.95,
    )
    record = recorder.get_record(run_id)
    assert record.intent.type.value == "analysis"
    assert record.intent.analysis_type.value == "differential_expression"
    assert record.intent.confidence == 0.95


def test_recorder_records_parameters():
    """record_parameters 更新参数。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    recorder.record_parameters(run_id, input_files=["data/counts.csv"], genes=["TP53", "BRCA1"])
    record = recorder.get_record(run_id)
    assert record.parameters.input_files == ["data/counts.csv"]
    assert record.parameters.genes == ["TP53", "BRCA1"]


def test_recorder_records_step():
    """record_step 追加步骤记录。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    recorder.record_step(
        run_id,
        step_id="step-1",
        step_type="analysis",
        tool="run_analysis",
        params={"analysis_type": "differential_expression"},
        output={"status": "success", "result": {"result_file": "out.de_results.csv"}},
    )
    record = recorder.get_record(run_id)
    assert len(record.steps) == 1
    step = record.steps[0]
    assert step.step_id == "step-1"
    assert step.step_type.value == "analysis"
    assert step.tool == "run_analysis"
    assert step.output is not None
    assert step.output.status.value == "success"


def test_recorder_accepts_open_skill_tool_name():
    """技能步骤的 tool 名不限于内置 agent 工具。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={"type": "general", "original_input": "skill"},
        parameters={},
        user_input="skill",
        context={},
    )
    recorder.record_step(
        run_id,
        step_id="skill-1",
        step_type="general",
        tool="test_skill",
        params={},
    )
    assert recorder.get_record(run_id).steps[0].tool == "test_skill"


def test_recorder_records_multiple_steps():
    """多步骤正确追加并保持顺序。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    recorder.record_step(
        run_id,
        "step-1",
        "analysis",
        "run_analysis",
        {},
        output={"status": "needs_script_confirmation"},
    )
    recorder.record_step(
        run_id,
        "step-2",
        "analysis",
        "run_analysis",
        {},
        output={"status": "success", "result": {"file": "out.csv"}},
    )
    record = recorder.get_record(run_id)
    assert len(record.steps) == 2
    assert record.steps[0].step_id == "step-1"
    assert record.steps[1].step_id == "step-2"
    assert record.steps[0].output.status.value == "needs_script_confirmation"
    assert record.steps[1].output.status.value == "success"


def test_recorder_finish_run_returns_path():
    """finish_run 返回 WRROC 存储路径。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    recorder.record_step(
        run_id, "step-1", "analysis", "run_analysis", {}, output={"status": "success"}
    )
    recorder.record_output(run_id, name="de.csv", path="data/de.csv", type="csv")
    recorder.record_output(run_id, name="de.csv", path="data/de.csv", type="csv")
    path = recorder.finish_run(run_id)
    assert path.name == "workflow.json"
    assert path.parent.name == run_id
    outputs = json.loads(path.read_text(encoding="utf-8"))["outputs"]
    assert outputs == [{"name": "de.csv", "path": "data/de.csv", "type": "csv", "meta": {}}]


def test_finish_run_skips_snapshot_in_local_mode(tmp_path, monkeypatch):
    """本地客户端没有 git 仓库，只落盘 WRROC、不建 worktree。"""
    monkeypatch.setenv("CELLSPATIO_LOCAL", "1")
    recorder = WorkflowRecorder(wrroc_base_dir=str(tmp_path / "wrroc"), repo_root=tmp_path)
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    recorder.record_step(
        run_id, "step-1", "analysis", "run_analysis", {}, output={"status": "success"}
    )
    path = recorder.finish_run(run_id)
    assert path.is_file()
    assert not (tmp_path / "snapshots").exists()


def test_recorder_export_json():
    """export_json 返回完整 JSON 字符串。"""
    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={"input_files": ["data.csv"]},
        user_input="test",
        context={},
    )
    recorder.record_step(
        run_id,
        "s1",
        "analysis",
        "run_analysis",
        {},
        output={"status": "success", "result": {"file": "out.csv"}},
    )
    recorder.finish_run(run_id)
    json_str = recorder.export_json(run_id)
    assert "run_id" in json_str
    assert "differential_expression" in json_str
    assert "run_analysis" in json_str


def test_recorder_export_jsonl():
    """export_jsonl 返回每行一个步骤的 JSONL。"""
    import json

    recorder = WorkflowRecorder()
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    recorder.record_step(
        run_id,
        "s1",
        "analysis",
        "run_analysis",
        {"analysis_type": "de"},
        output={"status": "success", "result": {"file": "out1.csv"}},
    )
    recorder.record_step(
        run_id,
        "s2",
        "analysis",
        "run_analysis",
        {},
        output={"status": "success", "result": {"file": "out2.csv"}},
    )
    recorder.finish_run(run_id)
    jsonl = recorder.export_jsonl(run_id)
    lines = jsonl.strip().split("\n")
    assert len(lines) == 2
    for line in lines:
        data = json.loads(line)
        assert data["run_id"] == run_id
        assert "step" in data


def test_recorder_get_nonexistent_returns_none():
    """获取不存在的 run_id 返回 None。"""
    recorder = WorkflowRecorder()
    assert recorder.get_record("nonexistent") is None


def test_recorder_contextvar_isolation():
    """不同 run_id 的记录互不干扰（contextvars 隔离）。"""
    recorder = WorkflowRecorder()
    run_id1 = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test1",
        },
        parameters={},
        user_input="test1",
        context={},
    )
    run_id2 = recorder.start_execution(
        intent={"type": "analysis", "analysis_type": "single_cell", "original_input": "test2"},
        parameters={},
        user_input="test2",
        context={},
    )
    recorder.record_step(
        run_id1, "s1", "analysis", "run_analysis", {}, output={"status": "success"}
    )
    recorder.record_step(
        run_id2, "s1", "analysis", "run_analysis", {}, output={"status": "needs_input"}
    )
    r1 = recorder.get_record(run_id1)
    r2 = recorder.get_record(run_id2)
    assert r1.intent.analysis_type.value == "differential_expression"
    assert r2.intent.analysis_type.value == "single_cell"
    assert len(r1.steps) == 1
    assert len(r2.steps) == 1
    assert r1.steps[0].output.status.value == "success"
    assert r2.steps[0].output.status.value == "needs_input"


def test_start_execution_preserves_skill_plan():
    """start_execution 入参中的 skill_plan 不再被白名单吞掉。"""
    import tempfile

    recorder = WorkflowRecorder(wrroc_base_dir=tempfile.mkdtemp())
    plan = {"analysis_type": "differential_expression", "plan": ["质控"]}
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "x",
            "confidence": 1.0,
        },
        parameters={"input_files": ["a.csv"], "skill_plan": plan},
        user_input="x",
        context={},
    )
    exec_ = recorder.get_record(run_id)
    assert exec_.parameters.skill_plan == plan


def test_instances_do_not_share_runs(tmp_path):
    """两个 recorder 实例的运行表互不可见。"""
    recorder_a = WorkflowRecorder(wrroc_base_dir=str(tmp_path / "a"))
    recorder_b = WorkflowRecorder(wrroc_base_dir=str(tmp_path / "b"))
    run_id = recorder_a.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "a",
        },
        parameters={},
        user_input="a",
        context={},
    )

    assert recorder_a.get_record(run_id) is not None
    assert run_id in recorder_a.get_context()
    assert recorder_b.get_record(run_id) is None
    assert recorder_b.get_context() == {}


def test_same_instance_isolated_across_threads(tmp_path):
    """同一实例在不同线程上下文中运行表隔离。"""
    import contextvars
    import threading

    recorder = WorkflowRecorder(wrroc_base_dir=str(tmp_path / "wrroc"))
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "main",
        },
        parameters={},
        user_input="main",
        context={},
    )
    worker_ctx: dict = {}

    def worker() -> None:
        worker_ctx.update(contextvars.copy_context().run(recorder.get_context))

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()

    assert worker_ctx == {}
    assert run_id in recorder.get_context()
    assert recorder.get_record(run_id) is not None


def test_finish_run_keeps_record_in_context(tmp_path, monkeypatch):
    """finish_run 后记录仍保留在上下文中（行为不变）。"""
    monkeypatch.setenv("CELLSPATIO_LOCAL", "1")
    recorder = WorkflowRecorder(wrroc_base_dir=str(tmp_path / "wrroc"), repo_root=tmp_path)
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    recorder.finish_run(run_id)

    assert run_id in recorder.get_context()
    assert recorder.get_record(run_id) is not None


def test_finish_run_writes_provenance_and_capsule(tmp_path, monkeypatch):
    """完成运行写入溯源，并把同一份摘要写进分析胶囊。"""
    provenance = {"mode": "package", "app_build": "cellspatio-1+abc"}
    monkeypatch.setattr(
        "src.control.workflow_recorder.capture_provenance",
        lambda **kwargs: provenance,
    )
    capsule = tmp_path / "capsule"
    capsule.mkdir()
    (capsule / "meta.json").write_text(json.dumps({"params": {}, "results": {}}), encoding="utf-8")
    recorder = WorkflowRecorder(wrroc_base_dir=str(tmp_path / "wrroc"), repo_root=tmp_path)
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": "differential_expression",
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    recorder.record_output(run_id, name="capsule", path=str(capsule), type="other")

    recorder.finish_run(run_id)

    stored = json.loads((tmp_path / "wrroc" / run_id / "workflow.json").read_text(encoding="utf-8"))
    assert stored["meta"]["provenance"] == provenance
    capsule_meta = json.loads((capsule / "meta.json").read_text(encoding="utf-8"))
    assert capsule_meta["provenance"] == provenance
    assert not (tmp_path / "snapshots").exists()


@pytest.mark.parametrize("analysis_type", ["differential_expression", "spatial"])
@pytest.mark.parametrize("mode", ["package", "git"])
def test_finish_run_hashes_successful_step_script_without_capsule(
    tmp_path, monkeypatch, analysis_type, mode
):
    """完成运行在 Git 与打包模式都按成功步骤采集指纹。"""
    captured = {}

    def fake_capture(**kwargs):
        captured.update(kwargs)
        script = kwargs.get("script")
        return {
            "mode": mode,
            "script_sha256": sha256_text(script) if script else None,
        }

    monkeypatch.setattr("src.control.workflow_recorder.capture_provenance", fake_capture)
    recorder = WorkflowRecorder(wrroc_base_dir=str(tmp_path / "wrroc"), repo_root=tmp_path)
    run_id = recorder.start_execution(
        intent={
            "type": "analysis",
            "analysis_type": analysis_type,
            "original_input": "test",
        },
        parameters={},
        user_input="test",
        context={},
    )
    execution = recorder.get_record(run_id)
    execution.meta["dynamic_script"] = {
        "status": "success",
        "script": "print('approved')",
    }
    recorder.record_step(
        run_id,
        step_id="script_execution_0",
        step_type="analysis",
        tool="Rscript",
        params={"script": "print('failed')"},
        output={"status": "error", "error": "failed"},
    )
    recorder.record_step(
        run_id,
        step_id="script_execution_1",
        step_type="analysis",
        tool="Rscript",
        params={"script": "print('actual success')"},
        output={"status": "success", "result": {"returncode": 0}},
    )

    recorder.finish_run(run_id)

    assert captured["script"] == "print('actual success')"
    stored = json.loads((tmp_path / "wrroc" / run_id / "workflow.json").read_text(encoding="utf-8"))
    assert stored["meta"]["provenance"]["script_sha256"] == sha256_text("print('actual success')")
    assert execution.meta["dynamic_script"]["script"] == "print('approved')"
