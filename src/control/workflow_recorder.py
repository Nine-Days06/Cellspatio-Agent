"""WorkflowRecorder：自动记录工作流执行的 intent/params/steps/outputs。

设计：
- 使用 contextvars 实现运行级隔离（同一进程并发多 run_id）
- 内存记录，显式 export_json/export_jsonl 导出
- 线程安全：contextvars 天然隔离，单 run_id 串行记录
- 完成时自动落盘到 WRROCStore
- 自动写入 LightRAG 知识图谱 (KGMemory)
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import logging
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any

from src.control.kg_memory import KGMemory
from src.control.provenance import capture_provenance
from src.control.wrroc_store import WRROCStore
from src.schemas.workflow import (
    AnalysisType,
    IntentRecord,
    IntentType,
    ParameterRecord,
    StepOutput,
    StepType,
    TerminalStatus,
    WorkflowExecution,
    WorkflowRun,
    WorkflowStep,
)
from src.ui.confirm_protocol import script_binding

logger = logging.getLogger(__name__)


class WorkflowRecorder:
    """工作流执行记录器。

    用法：
        recorder = WorkflowRecorder()
        run_id = recorder.start_execution(intent, params, user_input, context)
        recorder.record_intent(run_id, ...)
        recorder.record_parameters(run_id, ...)
        recorder.record_step(run_id, ...)
        recorder.finish_run(run_id)  # 自动落盘到 WRROCStore
    """

    def __init__(
        self,
        wrroc_base_dir: str = ".wrroc",
        repo_root: Path | str | None = None,
        kg_memory: KGMemory | None = None,
    ):
        self.store = WRROCStore(Path(wrroc_base_dir))
        self.repo_root = Path(repo_root) if repo_root else Path.cwd()
        self.kg_memory = kg_memory
        # 实例级上下文变量：run_id -> WorkflowExecution；不同 recorder 互不可见。
        self._context: contextvars.ContextVar[dict[str, WorkflowExecution] | None] = (
            contextvars.ContextVar(f"workflow_run_context_{uuid.uuid4().hex}", default=None)
        )

    def _current_context(self) -> dict[str, WorkflowExecution]:
        """获取或初始化当前 context 下的运行表。"""
        ctx = self._context.get()
        if ctx is None:
            ctx = {}
            self._context.set(ctx)
        return ctx

    def get_context(self) -> dict[str, WorkflowExecution]:
        """获取上下文字典（供外部获取 run_id 列表）。"""
        return self._current_context()

    def start_execution(
        self,
        intent: dict[str, Any],
        parameters: dict[str, Any],
        user_input: str,
        context: dict[str, Any],
        run_id: str | None = None,
    ) -> str:
        """开始新的执行记录，返回 run_id。"""
        run_id = run_id or f"run-{uuid.uuid4().hex[:8]}"
        if run_id in {".", ".."} or "/" in run_id or "\\" in run_id or Path(run_id).is_absolute():
            raise ValueError(f"run_id 不能包含路径分隔符: {run_id!r}")

        # 创建初始记录
        intent_record = IntentRecord(**intent)
        param_record = ParameterRecord(**parameters)
        execution = WorkflowExecution(
            run_id=run_id,
            intent=intent_record,
            parameters=param_record,
            meta={"user_input": user_input, "context": context},
        )

        # 写入上下文
        ctx = self._current_context()
        ctx[run_id] = execution
        return run_id

    def _get_execution(self, run_id: str) -> WorkflowExecution | None:
        ctx = self._current_context()
        return ctx.get(run_id)

    def _require_execution(self, run_id: str) -> WorkflowExecution:
        exec_ = self._get_execution(run_id)
        if exec_ is None:
            raise KeyError(f"Run ID not found: {run_id}")
        return exec_

    def record_intent(
        self,
        run_id: str,
        intent_type: str,
        analysis_type: str | None = None,
        original_input: str = "",
        confidence: float = 1.0,
    ) -> None:
        """记录/更新意图解析结果。"""
        exec_ = self._require_execution(run_id)
        exec_.intent = IntentRecord(
            type=IntentType(intent_type),
            analysis_type=AnalysisType(analysis_type) if analysis_type else None,
            original_input=original_input,
            confidence=confidence,
        )

    def record_parameters(
        self,
        run_id: str,
        input_files: list[str] | None = None,
        genes: list[str] | None = None,
        sources: list[str] | None = None,
        dataset_ids: list[str] | None = None,
    ) -> None:
        """记录/更新参数提取结果。"""
        exec_ = self._require_execution(run_id)
        exec_.parameters = ParameterRecord(
            input_files=input_files or [],
            genes=genes or [],
            sources=sources or [],
            dataset_ids=dataset_ids or [],
        )

    def record_step(
        self,
        run_id: str,
        step_id: str,
        step_type: StepType | str,
        tool: str | None,
        params: dict[str, Any],
        output: dict[str, Any] | None = None,
    ) -> None:
        """记录单步执行结果。"""
        exec_ = self._require_execution(run_id)

        step_output = None
        if output:
            step_output = StepOutput(
                status=TerminalStatus(output.get("status", "success")),
                result=output.get("result"),
                error=output.get("error"),
            )

        step = WorkflowStep(
            step_id=step_id,
            step_type=StepType(step_type),
            tool=tool,
            params=params,
            output=step_output,
        )
        exec_.add_step(step)

    def record_output(
        self,
        run_id: str,
        *,
        name: str,
        path: str,
        type: str = "other",
        meta: dict[str, Any] | None = None,
    ) -> None:
        """记录一个产物；重复路径只保留首次。"""
        exec_ = self._require_execution(run_id)
        if any(output.path == path for output in exec_.outputs):
            return
        from src.schemas.workflow import WorkflowOutput

        exec_.add_output(WorkflowOutput(name=name, path=path, type=type, meta=meta or {}))

    def save_pending_script(self, run_id: str, result: dict[str, Any]) -> Path:
        """保存动态脚本准备事实；不创建完成快照或发布 KG。"""
        exec_ = self._require_execution(run_id)
        exec_.meta["dynamic_script"] = deepcopy(
            {
                "status": "pending",
                **script_binding(
                    result["analysis_type"],
                    result["params"],
                    result["script"],
                    result.get("method_context"),
                    exec_.meta.get("context", {}).get("session_id"),
                ),
            }
        )
        return self.save_run(run_id)

    def save_run(self, run_id: str) -> Path:
        """原子保存当前运行事实；不触发完成快照或 KG。"""
        return self.store.persist(self._to_workflow_run(self._require_execution(run_id)))

    def restore_pending_script(self, run_id: str, preparation: dict[str, Any]) -> WorkflowExecution:
        """核验可明确确认的准备绑定；已知失败可重试，未知中断不可重跑。"""
        execution = self.restore_run(run_id)
        facts = execution.meta.get("dynamic_script") or {}
        if facts.get("status") not in ("pending", "failed") or facts != {
            "status": facts.get("status"),
            **preparation,
        }:
            raise ValueError("待确认运行与会话、分析类型、脚本、参数或方法上下文不匹配")
        return execution

    def restore_run(self, run_id: str) -> WorkflowExecution:
        """从 WRROC 恢复原运行到当前 recorder；未知或记录身份错配时拒绝。"""
        run = self.store.load(run_id)
        if run is None or run.run_id != run_id:
            raise KeyError(f"Run ID not found: {run_id}")
        execution = WorkflowExecution(
            run_id=run.run_id,
            timestamp=run.timestamp,
            intent=IntentRecord(**run.intent.model_dump()),
            parameters=ParameterRecord(**run.params),
            steps=run.steps,
            outputs=run.outputs,
            meta={
                "user_input": run.input.user_input,
                "context": run.input.context,
                **run.meta,
            },
        )
        self._current_context()[run_id] = execution
        return execution

    def finish_run(self, run_id: str) -> Path:
        """结束记录，写入运行溯源并落盘到 WRROCStore。"""
        exec_ = self._require_execution(run_id)
        exec_.meta["provenance"] = self._capture_provenance(exec_)
        self._attach_capsule_provenance(exec_, exec_.meta["provenance"])
        # 转换为 WorkflowRun 并持久化
        run = self._to_workflow_run(exec_)
        wf_path = self.store.persist(run)
        # QC 的逐细胞证据和路径只留本地，不触发 Git 快照或共享 KG。
        if exec_.intent.analysis_type == AnalysisType.SINGLE_CELL:
            return wf_path
        # 自动写入 LightRAG 知识图谱
        if self.kg_memory:
            self.kg_memory.ingest(exec_)
        return wf_path

    def _capture_provenance(self, exec_: WorkflowExecution) -> dict[str, Any]:
        """采集本次运行的构建、Git、脚本、输入输出和环境摘要。"""
        return capture_provenance(
            script=self._script_for_provenance(exec_),
            inputs=self._input_paths(exec_),
            outputs=self._output_paths(exec_),
            repo_root=self.repo_root,
        )

    @staticmethod
    def _script_for_provenance(exec_: WorkflowExecution) -> str | None:
        """从动态脚本、胶囊或已登记脚本产物中取实际脚本。"""
        dynamic = exec_.meta.get("dynamic_script") or {}
        script = dynamic.get("script")
        if isinstance(script, str) and script:
            return script
        for output in exec_.outputs:
            path = Path(output.path)
            if output.name == "capsule":
                script_path = path / "script.R"
            elif path.name == "script.R":
                script_path = path
            else:
                continue
            if script_path.is_file():
                return script_path.read_text(encoding="utf-8")
        return None

    @staticmethod
    def _input_paths(exec_: WorkflowExecution) -> list[str]:
        """汇总参数、动态脚本与下载资产中的输入路径。"""
        candidates: list[str] = list(exec_.parameters.input_files)
        dynamic_params = (exec_.meta.get("dynamic_script") or {}).get("params") or {}
        for key in ("input_file", "group_csv"):
            value = dynamic_params.get(key)
            if value:
                candidates.append(str(value))
        for asset in (exec_.meta.get("context") or {}).get("downloaded_assets", []):
            value = asset.get("access_path")
            if value:
                candidates.append(str(value))
        return list(dict.fromkeys(candidates))

    @staticmethod
    def _output_paths(exec_: WorkflowExecution) -> list[str]:
        """汇总已登记输出与执行结果中的输出路径。"""
        capsule_roots = [Path(output.path) for output in exec_.outputs if output.name == "capsule"]
        candidates = [
            output.path
            for output in exec_.outputs
            if output.type != "other"
            and not any(Path(output.path).is_relative_to(root) for root in capsule_roots)
        ]
        result = (exec_.meta.get("execution_result") or {}).get("results") or {}
        for key in ("output_file", "plot_file"):
            value = result.get(key)
            if value:
                candidates.append(str(value))
        return list(dict.fromkeys(candidates))

    @staticmethod
    def _attach_capsule_provenance(exec_: WorkflowExecution, provenance: dict[str, Any]) -> None:
        """把同一份溯源摘要写进分析胶囊；胶囊损坏不影响运行记录。"""
        for output in exec_.outputs:
            if output.name != "capsule":
                continue
            capsule_root = Path(output.path)
            meta_path = capsule_root / "meta.json"
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.warning("读取胶囊元数据失败，跳过溯源写入: %s", exc)
                continue
            if not isinstance(meta, dict):
                continue
            meta["provenance"] = provenance
            try:
                meta_path.write_text(
                    json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except OSError as exc:
                logger.warning("写入胶囊溯源失败: %s", exc)
                continue
            # 胶囊 meta.json 在产物登记后又被改写，同步更新已记录的哈希。
            for item in exec_.outputs:
                path = Path(item.path)
                if path.is_file() and path.is_relative_to(capsule_root):
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    if item.meta.get("sha256"):
                        item.meta["sha256"] = digest
                        item.meta["size_bytes"] = path.stat().st_size

    def _to_workflow_run(self, exec_: WorkflowExecution) -> WorkflowRun:
        """将 WorkflowExecution 转换为 WorkflowRun 供 WRROCStore 使用。"""
        from src.schemas.workflow import (
            StepOutput,
            StepType,
            TerminalStatus,
            WorkflowInput,
            WorkflowIntent,
            WorkflowOutput,
            WorkflowRun,
            WorkflowStep,
        )

        # 转换 steps
        steps = []
        for step in exec_.steps:
            step_output = None
            if step.output:
                step_output = StepOutput(
                    status=TerminalStatus(step.output.status.value),
                    result=step.output.result,
                    error=step.output.error,
                )
            steps.append(
                WorkflowStep(
                    step_id=step.step_id,
                    step_type=StepType(step.step_type.value),
                    tool=step.tool,
                    params=step.params,
                    output=step_output,
                    timestamp=step.timestamp,
                )
            )

        return WorkflowRun(
            run_id=exec_.run_id,
            timestamp=exec_.timestamp,
            intent=WorkflowIntent(
                type=exec_.intent.type,
                analysis_type=exec_.intent.analysis_type,
                original_input=exec_.intent.original_input,
                confidence=exec_.intent.confidence,
            ),
            params=exec_.parameters.model_dump(),
            input=WorkflowInput(
                user_input=exec_.meta.get("user_input", ""),
                context=exec_.meta.get("context", {}),
            ),
            steps=steps,
            outputs=[
                WorkflowOutput(name=o.name, path=o.path, type=o.type, meta=o.meta)
                for o in exec_.outputs
            ],
            meta=exec_.meta,
        )

    def get_record(self, run_id: str) -> WorkflowExecution | None:
        """获取执行记录（未 finish 也可获取）。"""
        return self._get_execution(run_id)

    def export_json(self, run_id: str, indent: int = 2) -> str:
        """导出完整记录为 JSON 字符串。"""
        exec_ = self._require_execution(run_id)
        return exec_.to_json(indent=indent)

    def export_jsonl(self, run_id: str) -> str:
        """导出 JSONL（每行一个步骤，含 run_id 与 timestamp）。"""
        exec_ = self._require_execution(run_id)
        return exec_.to_jsonl()
