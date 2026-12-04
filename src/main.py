import logging
import os
from pathlib import Path
from typing import Any

# 必须最先加载：触发 load_dotenv，保证 R_HOME/NCBI_* 等在组件初始化前可见
import src.config  # noqa: F401
from src.analysis.r_executor import RExecutor
from src.analysis.visualization import Visualizer
from src.config import (
    BASE_DIR,
    LLM_PROVIDER,
    data_root,
    env_flag,
    get_current_llm,
    is_local_mode,
    migrate_legacy_knowledge_dir,
)
from src.control.agent_runtime import AgentRuntime
from src.control.intent_parser import IntentParser
from src.control.kg_memory import KGMemory
from src.control.kg_projects import ProjectKGMemory
from src.control.kg_query import KGQuery
from src.control.r_script_generator import RScriptGenerator
from src.control.router import ModalRouter
from src.control.workflow_manager import WorkflowManager
from src.control.workflow_recorder import WorkflowRecorder
from src.data.registry import FetcherRegistry
from src.data.storage import FetcherStorage
from src.knowledge.backend import (
    LocalKnowledgeSearchBackend,
    OffKnowledgeSearchBackend,
    RemoteKnowledgeSearchBackend,
    SelectableKnowledgeSearchBackend,
    ServerKnowledgeSearchBackend,
)
from src.knowledge.knowledge_builder import KnowledgeBuilder
from src.knowledge.lightrag_client import LightRAGClient
from src.knowledge.llm_factory import build_embedding_func, build_llm_func
from src.knowledge.local_library import LocalKnowledgeLibrary, default_library_path
from src.knowledge.settings import KnowledgeSettingsStore
from src.llm_settings import (
    PRESETS,
    LlmSettingsStore,
    build_llm_client,
    find_preset,
    injected_provider_keys,
    provider_keys_from_env,
)
from src.model_catalog import ModelCatalog
from src.skills.loader import SkillLoader
from src.skills.registry import SkillRegistry
from src.ui.analysis_roots import AnalysisRoots
from src.ui.session_store import SessionStore

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class CellSpatioAgent:
    """CellSpatio 单细胞与时空组学分析智能体主类"""

    def __init__(self, config: dict[str, Any] | None = None):
        self.config = config or {}

        # 模型设置：桌面端由界面写入 llm.json，密钥来自环境变量；缺失时回退关键词/模板。
        self.llm_settings_store = LlmSettingsStore()
        # models.dev 目录只在桌面 API 启动后后台刷新；这里同步读旧缓存，不阻塞启动。
        self.model_catalog = ModelCatalog()
        settings = self.llm_settings_store.get()
        # 供应商 Key 只留内存；旧版单 Key 归入当前保存的供应商，保持升级兼容。
        self.llm_api_keys = {**provider_keys_from_env(), **injected_provider_keys()}
        self.llm_api_key = os.environ.get("CELLSPATIO_LLM_API_KEY", "").strip()
        if self.llm_api_key and settings.provider:
            self.llm_api_keys.setdefault(settings.provider, self.llm_api_key)
        llm_client, llm_model, llm_configured = self._initial_llm()
        self.llm_client = llm_client
        self.llm_model = llm_model
        self.llm_configured = llm_configured
        # 推理强度是全局默认：持久化在 llm.json，按供应商预设决定参数样式。
        self.llm_reasoning_effort = self._valid_effort(
            settings.provider or LLM_PROVIDER, llm_model, settings.reasoning_effort
        )
        self.llm_effort_style = self._effort_style(settings.provider or LLM_PROVIDER, llm_model)

        # 初始化各个组件
        self.intent_parser = IntentParser(llm_client=llm_client, model=llm_model)

        # 推导 git 仓库根目录：优先 repo_root 配置，其次从 knowledge_dir/data_dir 推导父目录
        repo_root = self.config.get("repo_root")
        if not repo_root:
            # 从 knowledge_dir 或 data_dir 推导父目录作为 git 仓库根
            for key in ("knowledge_dir", "data_dir"):
                val = self.config.get(key)
                if val:
                    repo_root = str(Path(val).parent)
                    break
        if not repo_root:
            repo_root = "."

        # 会话库与分析产物根由应用持有，构造期注入到各消费方，避免 helper 内重复新建。
        self.session_store = SessionStore()
        # 本地客户端的工作目录就是数据根，产物直接落 <data>/analysis，不再套一层 data。
        local = is_local_mode()
        self.analysis_roots = AnalysisRoots(
            self.session_store,
            repo_root,
            data_root=Path.cwd() if local else None,
            single_user=local,
        )

        # P3c 记忆闭环：真实 LLM/embedding 的 KGMemory，finish_run 时增量写入。
        # 本地客户端不带 PostgreSQL，跳过 KG 记忆；所有消费方都已允许 None。
        self.kg_memory: KGMemory | None = None
        self.local_kg: ProjectKGMemory | None = None
        if not is_local_mode():
            try:
                kg_llm_func, _ = build_llm_func()
                self.kg_memory = KGMemory(
                    working_dir=Path(repo_root) / ".wrroc" / "kg_memory",
                    llm_model_func=kg_llm_func,
                    embedding_func=build_embedding_func(),
                )
            except Exception as e:  # noqa: BLE001 - LLM 配置缺失时记忆闭环降级为 mock
                logger.warning("KGMemory real func init failed, fallback to mock: %s", e)
                self.kg_memory = KGMemory(working_dir=Path(repo_root) / ".wrroc" / "kg_memory")
        elif env_flag("CELLSPATIO_LOCAL_KG"):
            try:
                kg_llm_func, _ = build_llm_func()
                self.local_kg = ProjectKGMemory(
                    Path(repo_root) / ".wrroc" / "kg_memory",
                    llm_model_func=kg_llm_func,
                    embedding_func=build_embedding_func(),
                    store=self.session_store,
                )
            except Exception as e:  # noqa: BLE001 - 本地 KG 是可选增强，失败不阻断启动
                logger.warning("local KG init failed, memory disabled: %s", e)
                self.local_kg = None

        self.workflow_recorder = WorkflowRecorder(
            wrroc_base_dir=str(Path(repo_root) / ".wrroc"),
            repo_root=Path(repo_root),
            kg_memory=self.kg_memory or self.local_kg,
        )

        llm_cfg = self.config.get("llm", {})
        provider = llm_cfg.get("provider")
        lightrag_config = {"provider": provider} if provider not in (None, "mock") else {}

        self.knowledge_client = LightRAGClient(
            working_dir=self.config.get("knowledge_dir", "./knowledge_base"),
            config=lightrag_config,
        )
        self.server_knowledge_backend = ServerKnowledgeSearchBackend(self.knowledge_client)
        self.knowledge_library: LocalKnowledgeLibrary | None = None
        if is_local_mode():
            migrate_legacy_knowledge_dir()
            try:
                self.knowledge_library = LocalKnowledgeLibrary(default_library_path())
            except Exception as exc:  # noqa: BLE001 - 本地库故障不应阻断分析
                logger.warning("local knowledge library init failed: %s", exc)
        self.knowledge_settings_store = KnowledgeSettingsStore()
        backends = {
            "server": self.server_knowledge_backend,
            "off": OffKnowledgeSearchBackend(),
        }
        if self.knowledge_library is not None:
            backends["local"] = LocalKnowledgeSearchBackend(self.knowledge_library)
        backends["remote"] = RemoteKnowledgeSearchBackend(self.knowledge_settings_store)
        self.knowledge_backend = SelectableKnowledgeSearchBackend(
            self.knowledge_settings_store.settings, backends
        )
        self.r_executor = RExecutor()
        self.visualizer = Visualizer()
        self.r_script_generator = RScriptGenerator(llm_client=llm_client, model=llm_model)

        from src.knowledge.methods_kb import MethodsKb

        self.methods_kb = MethodsKb(
            client=LightRAGClient(
                working_dir=self.config.get("methods_knowledge_dir", "./knowledge_base_methods"),
                config=lightrag_config,
            ),
            cards_dir=Path(__file__).resolve().parents[1] / "knowledge_base_methods_cards",
        )

        default_data_dir = str(data_root() / "raw") if is_local_mode() else "data/raw"
        self.storage = FetcherStorage(base_dir=self.config.get("data_dir", default_data_dir))
        self.fetcher_registry = FetcherRegistry.build_default(storage=self.storage)
        self.knowledge_builder = KnowledgeBuilder(
            self.knowledge_client, fetcher_registry=self.fetcher_registry
        )

        from src.analysis.result_explainer import ResultExplainer

        self.result_explainer = ResultExplainer(
            knowledge_client=self.knowledge_client,
            llm_client=llm_client,
            model=llm_model,
        )

        from src.analysis.code_repair import CodeRepairer

        self.code_repairer = CodeRepairer(llm_client=llm_client, model=llm_model)

        kg_query = None
        if self.kg_memory:
            kg_query = KGQuery(
                working_dir=Path(repo_root) / ".wrroc" / "kg_memory",
                kg_memory=self.kg_memory,  # 复用同一记忆库实例
            )
        elif self.local_kg:
            kg_query = self.local_kg

        self.workflow_manager = WorkflowManager(
            intent_parser=self.intent_parser,
            knowledge_client=self.knowledge_client,
            r_executor=self.r_executor,
            visualizer=self.visualizer,
            fetcher_registry=self.fetcher_registry,
            storage=self.storage,
            knowledge_builder=self.knowledge_builder,
            r_script_generator=self.r_script_generator,
            methods_kb=self.methods_kb,
            explainer=self.result_explainer,
            code_repairer=self.code_repairer,
            require_script_confirmation=(os.environ.get("SCRIPT_REQUIRE_CONFIRM", "1") == "1"),
            workflow_recorder=self.workflow_recorder,
            kg_query=kg_query,
            analysis_roots=self.analysis_roots,
            knowledge_backend=self.knowledge_backend,
            run_summary_sink=self.knowledge_library.add_run_summary
            if self.knowledge_library
            else None,
        )

        # 技能随安装目录走；repo_root 在客户端模式下是数据目录，不能用来找代码
        skills_dir = self.config.get("skills_dir") or BASE_DIR / "skills"
        # Phase 3 接线：技能平台装配（skills/ 下 5 个真实技能 → hint 提示 + route 生命周期）
        self.skill_registry = SkillRegistry(skills_dir=Path(skills_dir))
        self.skill_loader = SkillLoader(self.skill_registry)
        self.modal_router = ModalRouter(
            registry=self.skill_registry,
            loader=self.skill_loader,
            kg_memory=self.kg_memory,
        )

        # AgentRuntime: LLM tool loop; fallback to legacy workflow
        self.agent_runtime = AgentRuntime(
            llm_client=self.llm_client,
            model=self.llm_model,
            workflow_manager=self.workflow_manager,
            router=self.modal_router,
            reasoning_effort=self.llm_reasoning_effort,
            effort_style=self.llm_effort_style,
        )

        logger.info("CellSpatioAgent initialized")

    def _initial_llm(self) -> tuple[Any, str, bool]:
        """按已保存设置构造客户端；无设置时沿用环境变量配置。"""
        settings = self.llm_settings_store.get()
        api_key = self.llm_api_keys.get(settings.provider, "") or self.llm_api_key
        if settings.provider:
            try:
                client, model = build_llm_client(
                    settings.provider, settings.model, settings.base_url, api_key
                )
                return client, model, True
            except Exception as e:  # noqa: BLE001 - 配置不全时仍可回退
                logger.warning("saved LLM settings unusable: %s", e)
        try:
            client, model = get_current_llm()
            return client, model or "gpt-4o-mini", True
        except Exception as e:  # noqa: BLE001
            logger.warning("LLM client init failed, fallback to keyword/template: %s", e)
            return None, "gpt-4o-mini", False

    def _effort_style(self, provider: str, model: str) -> str:
        """按模型目录的能力决定参数样式；目录缺项时回退供应商预设。"""
        preset = find_preset(provider) or {}
        if preset.get("effort_param") == "thinking":
            return "thinking"
        catalog = getattr(self, "model_catalog", None)
        for item in (catalog.models_for(provider) if catalog is not None else None) or []:
            if item.get("id") == model:
                return item.get("effort_param", "")
        return preset.get("effort_param", "")

    def _valid_effort(self, provider: str, model: str, effort: str) -> str:
        """只保留模型目录确认过的档位；未知模型或无目录时清空。"""
        catalog = getattr(self, "model_catalog", None)
        for item in (catalog.models_for(provider) if catalog is not None else None) or []:
            if item.get("id") == model:
                return effort if effort in (item.get("efforts") or []) else ""
        return ""

    def apply_llm(
        self,
        provider: str,
        model: str,
        base_url: str = "",
        api_key: str = "",
        reasoning_effort: str | None = None,
    ) -> None:
        """热切换模型：重建客户端并同步所有持有客户端的组件。"""
        key = api_key or self.llm_api_keys.get(provider, "") or self.llm_api_key
        client, resolved = build_llm_client(provider, model, base_url, key)
        if api_key.strip():
            self.llm_api_keys[provider] = api_key.strip()
        self.llm_client = client
        self.llm_model = resolved
        self.llm_configured = True
        if reasoning_effort is not None:
            self.llm_reasoning_effort = reasoning_effort.strip()
        self.llm_effort_style = self._effort_style(provider, resolved)
        for component in (
            self.intent_parser,
            self.r_script_generator,
            self.result_explainer,
            self.code_repairer,
            self.agent_runtime,
        ):
            if hasattr(component, "llm_client"):
                component.llm_client = client
            if hasattr(component, "model"):
                component.model = resolved
        self.agent_runtime.reasoning_effort = getattr(self, "llm_reasoning_effort", "")
        self.agent_runtime.effort_style = self.llm_effort_style
        logger.info("LLM switched to %s/%s", provider, resolved)

    def connected_providers(self) -> list[str]:
        """Key 已就绪（或本身免 Key）的供应商；接口只回传 id。"""
        return [
            preset["id"]
            for preset in PRESETS
            if not preset.get("requires_key", True) or self.llm_api_keys.get(preset["id"])
        ]

    def clear_llm_key(self, provider: str | None = None) -> None:
        """清空指定供应商的内存 Key；已建立客户端保留到下次切换。"""
        if provider:
            self.llm_api_keys.pop(provider, None)
            return
        self.llm_api_keys.clear()
        self.llm_api_key = ""
        os.environ.pop("CELLSPATIO_LLM_API_KEY", None)
        self.llm_configured = False

    def execute_workflow(
        self, user_input: str, context: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """执行工作流（委托给 AgentRuntime 工具循环）"""
        context = dict(context) if context else {}
        context.setdefault("last_user_input", user_input)
        return self.agent_runtime.execute(user_input, context)

    def confirm_and_download(self, source: str, asset_id: str, query: str = "") -> dict[str, Any]:
        """确认并下载数据资产（UI/CLI 供用户在候选选择后调用）"""
        return self.workflow_manager.confirm_and_download(source, asset_id, query=query)

    def ingest_asset(self, source: str, asset_id: str) -> dict[str, Any]:
        """将资产写入知识库（知识流）"""
        return self.workflow_manager.ingest_asset_to_kb(source, asset_id)

    def execute_confirmed_script(
        self,
        analysis_type: str,
        params: dict[str, Any],
        script: str,
        method_context: str | None = None,
        session_id: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """用户确认脚本后执行（含 repair 循环）"""
        return self.workflow_manager.execute_confirmed_script(
            analysis_type,
            params,
            script,
            method_context=method_context,
            session_id=session_id,
            run_id=run_id,
        )

    def cancel_pending_script(
        self,
        analysis_type: str,
        params: dict[str, Any],
        script: str,
        method_context: str | None = None,
        session_id: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """取消并记录待确认运行；身份校验与持久化由控制层完成。"""
        return self.workflow_manager.cancel_pending_script(
            analysis_type, params, script, method_context, session_id, run_id
        )

    def replay(self, run_id: str) -> dict[str, Any]:
        """恢复历史运行快照（不重跑）"""
        from src.control.replay import replay_run

        return replay_run(run_id, repo_root=self.config.get("repo_root", Path.cwd()))

    def close(self) -> None:
        """释放后台资源（当前：KGMemory 事件循环）；幂等。"""
        if getattr(self, "kg_memory", None):
            self.kg_memory.close()
        if getattr(self, "local_kg", None):
            self.local_kg.close()

    def run(self, mode: str = "cli"):
        """运行智能体"""
        if mode == "cli":
            self._run_cli()
        elif mode == "web":
            self._run_web()
        else:
            raise ValueError(f"Unsupported mode: {mode}")

    def _run_cli(self):
        """命令行模式"""
        print("CellSpatio 单细胞与时空组学分析智能体已启动（CLI模式）")
        print("输入 'quit' 或 'exit' 退出\n")

        try:
            while True:
                try:
                    user_input = input("用户: ").strip()
                    if user_input.lower() in ["quit", "exit"]:
                        break

                    result = self.execute_workflow(user_input)
                    print(f"智能体: {result.get('message', result.get('response', '无响应'))}\n")

                except KeyboardInterrupt:
                    break
                except Exception as e:  # noqa: BLE001 - CLI 交互循环需兜底所有异常
                    print(f"错误: {e}\n")
        finally:
            # 退出前显式释放后台资源（KGMemory 事件循环），避免残留 pending worker
            self.close()

        print("感谢使用，再见！")

    def _run_web(self):
        """Web 界面模式 - 启动 FastAPI 服务（前端 dist 挂在 /，浏览器打开 http://127.0.0.1:8600）"""
        import subprocess
        import sys

        print("启动 Web 界面（FastAPI）...")
        subprocess.run([sys.executable, "-m", "src.api"], check=False)


if __name__ == "__main__":
    agent = CellSpatioAgent()
    agent.run("cli")
