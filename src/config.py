import logging
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# ── 项目路径 ──────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent


def env_flag(name: str) -> bool:
    """读取布尔环境变量：1/true/yes/on 为真。"""
    return os.environ.get(name, "0").strip().lower() in ("1", "true", "yes", "on")


def data_root() -> Path:
    """运行数据根目录：显式覆盖 > 本地客户端当前目录 > 项目 data 目录。

    桌面 sidecar 的工作目录就是数据目录，因此本地模式直接用 cwd，避免再多一层 data。
    """
    override = os.environ.get("CELLSPATIO_DATA_DIR", "").strip()
    if override:
        return Path(override)
    if env_flag("CELLSPATIO_LOCAL"):
        return Path.cwd()
    return Path.cwd() / "data"


def migrate_legacy_knowledge_dir() -> None:
    """旧版把知识库放在 <数据目录>/data/knowledge，桌面端迁到 <数据目录>/knowledge。"""
    root = data_root()
    legacy = root / "data" / "knowledge"
    target = root / "knowledge"
    if legacy.is_dir() and not target.exists():
        legacy.rename(target)


# 只从数据目录或安装目录加载 .env，避免打包版向上遍历吃到源码仓库的 .env。
for _env_file in (data_root() / ".env", BASE_DIR / ".env"):
    if _env_file.is_file():
        load_dotenv(_env_file)
        break


def env_int(name: str, default: int, *, minimum: int = 1) -> int:
    """读取整数环境变量；空值、非法值或低于下限时告警并回退默认值。"""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("invalid integer env %s=%r, fall back to %s", name, raw, default)
        return default
    if value < minimum:
        logger.warning(
            "integer env %s=%s below minimum %s, fall back to %s", name, value, minimum, default
        )
        return default
    return value


def env_float(name: str, default: float, *, minimum: float = 0.0) -> float:
    """读取浮点环境变量；空值、非法值或不高于下限时告警并回退默认值。"""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("invalid float env %s=%r, fall back to %s", name, raw, default)
        return default
    if value <= minimum:
        logger.warning(
            "float env %s=%s not above minimum %s, fall back to %s", name, value, minimum, default
        )
        return default
    return value


def is_local_mode() -> bool:
    """本地客户端模式：跳过登录，以及依赖 PostgreSQL 的记忆/快照。"""
    return env_flag("CELLSPATIO_LOCAL")


# ── LLM 供应商配置 ──────────────────────────────────────────
# 快捷切换：修改 AGENT_LLM_PROVIDER 即可切换供应商
# 向后兼容：若未设置 AGENT_LLM_PROVIDER，仍读取 LLM_PROVIDER
# 支持：deepseek / openai / zhipu
LLM_PROVIDER: str = (
    os.environ.get("AGENT_LLM_PROVIDER") or os.environ.get("LLM_PROVIDER") or "zhipu"
)
LLM_MAX_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "8192"))
LLM_TIMEOUT = int(os.environ.get("LLM_TIMEOUT", "120"))

# DeepSeek
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")

# 智谱AI
ZHIPU_API_KEY = os.environ.get("ZHIPU_API_KEY", "")
ZHIPU_MODEL = os.environ.get("ZHIPU_MODEL", "glm-4-Flash-250414")

# OpenAI 兼容 API
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4")

# ── Provider 配置字典 ────────────────────────────────────────
LLM_PROVIDER_CONFIGS = {
    "deepseek": {
        "api_key_env": "DEEPSEEK_API_KEY",
        "api_key": DEEPSEEK_API_KEY,
        "client_type": "openai",
        "model": DEEPSEEK_MODEL,
        "base_url": DEEPSEEK_BASE_URL,
        "extra_kwargs": {
            "temperature": 0,
            "max_tokens": LLM_MAX_TOKENS,
            "timeout": LLM_TIMEOUT,
            "response_format": {"type": "json_object"},
        },
        "extra_body": {"thinking": {"type": "disabled"}},
    },
    "openai": {
        "api_key_env": "OPENAI_API_KEY",
        "api_key": OPENAI_API_KEY,
        "client_type": "openai",
        "model": OPENAI_MODEL,
        "base_url": OPENAI_BASE_URL,
        "extra_kwargs": {"temperature": 0, "max_tokens": LLM_MAX_TOKENS, "timeout": LLM_TIMEOUT},
    },
    "zhipu": {
        "api_key_env": "ZHIPU_API_KEY",
        "api_key": ZHIPU_API_KEY,
        "client_type": "zhipuai",
        "model": ZHIPU_MODEL,
        "base_url": None,
        "extra_kwargs": {"temperature": 0, "max_tokens": LLM_MAX_TOKENS},
    },
}


def get_llm_config(provider: str | None = None) -> dict[str, Any]:
    """获取当前 LLM 配置"""
    provider = provider or LLM_PROVIDER
    if provider not in LLM_PROVIDER_CONFIGS:
        raise ValueError(
            f"不支持的 LLM 供应商: {provider}，可选: {list(LLM_PROVIDER_CONFIGS.keys())}"
        )
    return LLM_PROVIDER_CONFIGS[provider]


def get_current_llm():
    """获取当前配置的 LLM 客户端"""
    import zhipuai
    from openai import OpenAI

    config = get_llm_config()

    if config["client_type"] == "zhipuai":
        client = zhipuai.ZhipuAI(api_key=config["api_key"])
        return client, config["model"]
    else:
        client = OpenAI(
            api_key=config["api_key"],
            base_url=config["base_url"],
        )
        return client, config["model"]


# ── 外部数据源配置 ──────────────────────────────────────────
# GEO 检索复用 NCBI E-utilities
NCBI_API_KEY = os.environ.get("NCBI_API_KEY", "")
NCBI_EMAIL = os.environ.get("NCBI_EMAIL", "")

# 本地 Ollama（embedding 用）
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "bge-m3")
# 自动唤起：embedding 首次被使用时若 Ollama 未运行则拉起 ollama serve
OLLAMA_AUTOSTART = os.environ.get("OLLAMA_AUTOSTART", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
    "",
)
# 自动拉取：缺模型时是否自动下载（默认 0=不自动下载）。下载是用户资产决策：
# 模型目录由服务端 OLLAMA_MODELS 决定，自动拉取可能灌到错误目录。
OLLAMA_AUTO_PULL = os.environ.get("OLLAMA_AUTO_PULL", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# 随程序启动：应用启动时后台预热 Ollama，省掉首次提问前的等待。
# 实测（隔离冷实例）：「拉起服务→可应答」占首轮等待约 70%（4.22s / 5.99s），
# 模型从磁盘载入内存只占约 30%（1.77s），热态 0.03s——所以启动时拉起服务就能
# 吃掉大头，无需预热 embedding（那要长驻约 1.4GB 内存，不划算）。
# 开启时同时不做空闲自动关闭（见 ollama_runtime._idle_seconds），否则空闲后照样
# 被关掉，预热白做。默认 0 = 保持既有的按需唤起行为。
OLLAMA_EAGER_START = os.environ.get("OLLAMA_EAGER_START", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# 自动关闭：空闲超过该分钟数后关闭「本应用启动的」Ollama（<=0 表示不自动关闭）
try:
    OLLAMA_IDLE_MINUTES = int(os.environ.get("OLLAMA_IDLE_MINUTES", "10"))
except ValueError:
    # 手误的环境变量不该让整个应用起不来：回退默认并留痕
    OLLAMA_IDLE_MINUTES = 10
