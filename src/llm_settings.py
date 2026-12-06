"""LLM 供应商预设与桌面端模型设置（供应商/模型/地址落盘，密钥不落盘）。"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.config import data_root

# 预设参考 opencode 的多供应商模式：绝大多数是 OpenAI 兼容端点，zhipu 走官方 SDK。
PRESETS: list[dict[str, Any]] = [
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "client": "zhipuai",
        "base_url": "",
        "effort_param": "thinking",
        "models_dev_id": "zhipuai",
        "models": ["glm-4-flash", "glm-4-plus", "glm-4-air", "glm-4.6"],
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "client": "openai",
        "base_url": "https://api.deepseek.com",
        "models_dev_id": "deepseek",
        "models": ["deepseek-chat", "deepseek-reasoner"],
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "client": "openai",
        "base_url": "https://api.openai.com/v1",
        "effort_param": "reasoning_effort",
        "models_dev_id": "openai",
        "models": ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "o3-mini"],
    },
    {
        "id": "moonshot",
        "label": "Moonshot Kimi",
        "client": "openai",
        "base_url": "https://api.moonshot.cn/v1",
        "models_dev_id": "moonshotai",
        "models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
    },
    {
        "id": "dashscope",
        "label": "阿里云百炼 Qwen",
        "client": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models_dev_id": "alibaba",
        "models": ["qwen-max", "qwen-plus", "qwen-turbo", "qwen-long"],
    },
    {
        "id": "siliconflow",
        "label": "硅基流动 SiliconFlow",
        "client": "openai",
        "base_url": "https://api.siliconflow.cn/v1",
        "models_dev_id": "siliconflow",
        "models": [
            "deepseek-ai/DeepSeek-V3",
            "Qwen/Qwen2.5-72B-Instruct",
            "Qwen/Qwen2.5-7B-Instruct",
        ],
    },
    {
        "id": "minimax",
        "label": "MiniMax",
        "client": "openai",
        "base_url": "https://api.minimax.chat/v1",
        "models_dev_id": "minimax",
        "models": ["MiniMax-Text-01"],
    },
    {
        "id": "openrouter",
        "label": "OpenRouter",
        "client": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "models_dev_id": "openrouter",
        "models": [
            "openai/gpt-4o",
            "anthropic/claude-3.5-sonnet",
            "google/gemini-2.0-flash-001",
            "deepseek/deepseek-chat",
        ],
    },
    {
        "id": "groq",
        "label": "Groq",
        "client": "openai",
        "base_url": "https://api.groq.com/openai/v1",
        "models_dev_id": "groq",
        "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "mixtral-8x7b-32768"],
    },
    {
        "id": "together",
        "label": "Together AI",
        "client": "openai",
        "base_url": "https://api.together.xyz/v1",
        "models_dev_id": "togetherai",
        "models": [
            "meta-llama/Llama-3.3-70B-Instruct-Turbo",
            "Qwen/Qwen2.5-72B-Instruct-Turbo",
        ],
    },
    {
        "id": "fireworks",
        "label": "Fireworks AI",
        "client": "openai",
        "base_url": "https://api.fireworks.ai/inference/v1",
        "models_dev_id": "fireworks-ai",
        "models": ["accounts/fireworks/models/llama-v3p3-70b-instruct"],
    },
    {
        "id": "ollama",
        "label": "本地 Ollama",
        "client": "openai",
        "base_url": "http://localhost:11434/v1",
        "requires_key": False,
        "models": ["llama3.1", "qwen2.5", "deepseek-r1"],
    },
    {
        "id": "custom",
        "label": "自定义（OpenAI 兼容）",
        "client": "openai",
        "base_url": "",
        "models": [],
    },
]

PRESET_MAP = {preset["id"]: preset for preset in PRESETS}

# 环境变量里已有的 Key 同样视为已连接，方便本地/服务端配置。
KEY_ENV_VARS: dict[str, tuple[str, ...]] = {
    "zhipu": ("ZHIPU_API_KEY", "ZHIPUAI_API_KEY"),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "moonshot": ("MOONSHOT_API_KEY",),
    "dashscope": ("DASHSCOPE_API_KEY",),
    "siliconflow": ("SILICONFLOW_API_KEY",),
    "minimax": ("MINIMAX_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "groq": ("GROQ_API_KEY",),
    "together": ("TOGETHER_API_KEY",),
    "fireworks": ("FIREWORKS_API_KEY",),
}


def find_preset(provider: str) -> dict[str, Any] | None:
    """按 id 取供应商预设；未知返回 None（视为自定义 OpenAI 兼容）。"""
    return PRESET_MAP.get((provider or "").strip())


def provider_keys_from_env() -> dict[str, str]:
    """收集各供应商环境变量中的 Key；空值不占位。"""
    keys: dict[str, str] = {}
    for provider, names in KEY_ENV_VARS.items():
        value = next(
            (os.environ[name].strip() for name in names if os.environ.get(name, "").strip()),
            "",
        )
        if value:
            keys[provider] = value
    return keys


def injected_provider_keys() -> dict[str, str]:
    """桌面 sidecar 注入的 JSON Map；格式错误按未注入处理。"""
    raw = os.environ.get("CELLSPATIO_LLM_KEYS", "").strip()
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    return {
        str(provider): str(key)
        for provider, key in payload.items()
        if str(provider).strip() and str(key).strip()
    }


def clean_disabled_models(payload: Any) -> dict[str, list[str]]:
    """过滤禁用清单的脏值：只留非空字符串、去重并丢掉空供应商。"""
    if not isinstance(payload, dict):
        return {}
    cleaned: dict[str, list[str]] = {}
    for provider, ids in payload.items():
        if not isinstance(ids, list):
            continue
        models = list(dict.fromkeys(str(model).strip() for model in ids if str(model).strip()))
        if models:
            cleaned[str(provider).strip()] = models
    return {provider: models for provider, models in cleaned.items() if provider}


def build_llm_client(provider: str, model: str, base_url: str, api_key: str) -> tuple[Any, str]:
    """按预设构造 LLM 客户端；缺密钥或自定义缺地址时抛 ValueError。"""
    preset = find_preset(provider) or {"client": "openai", "base_url": "", "models": []}
    resolved_model = (model or "").strip() or (preset["models"][0] if preset["models"] else "")
    if not resolved_model:
        raise ValueError("未指定模型")
    if not api_key and provider != "ollama":
        raise ValueError("未填写 API Key")
    api_key = api_key or "ollama"  # 本地 Ollama 不校验 Key，SDK 要求非空

    if preset["client"] == "zhipuai":
        import zhipuai

        return zhipuai.ZhipuAI(api_key=api_key), resolved_model

    from openai import OpenAI

    resolved_base = (base_url or "").strip() or preset.get("base_url", "")
    if not resolved_base:
        raise ValueError("自定义供应商需要填写 Base URL")
    return OpenAI(api_key=api_key, base_url=resolved_base), resolved_model


@dataclass
class LlmSettings:
    """当前生效的模型设置，仅用于界面回显与初始化。"""

    provider: str = ""
    model: str = ""
    base_url: str = ""
    reasoning_effort: str = ""
    disabled_models: dict[str, list[str]] = field(default_factory=dict)
    onboarded: bool = False


class LlmSettingsStore:
    """JSON 落盘：供应商、模型、地址与引导完成标记；密钥不写文件。"""

    def __init__(self, path: Path | str | None = None) -> None:
        """解析路径并加载已有设置。"""
        override = os.environ.get("CELLSPATIO_LLM_SETTINGS", "").strip()
        self.path = Path(path or override or data_root() / "llm.json")
        self._lock = threading.Lock()
        self._settings = self._load()

    def _load(self) -> LlmSettings:
        """读取设置；文件缺失或损坏时返回空设置。"""
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return LlmSettings()
        if not isinstance(payload, dict):
            return LlmSettings()
        return LlmSettings(
            provider=str(payload.get("provider") or ""),
            model=str(payload.get("model") or ""),
            base_url=str(payload.get("base_url") or ""),
            reasoning_effort=str(payload.get("reasoning_effort") or ""),
            disabled_models=clean_disabled_models(payload.get("disabled_models")),
            onboarded=bool(payload.get("onboarded")),
        )

    def get(self) -> LlmSettings:
        """线程安全读取当前设置。"""
        with self._lock:
            return self._settings

    def save(
        self,
        *,
        provider: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        reasoning_effort: str | None = None,
        disabled_models: dict[str, list[str]] | None = None,
        onboarded: bool | None = None,
    ) -> LlmSettings:
        """更新并落盘设置；只写非密钥字段。"""
        with self._lock:
            if provider is not None:
                self._settings.provider = provider.strip()
            if model is not None:
                self._settings.model = model.strip()
            if base_url is not None:
                self._settings.base_url = base_url.strip()
            if reasoning_effort is not None:
                self._settings.reasoning_effort = reasoning_effort.strip()
            if disabled_models is not None:
                self._settings.disabled_models = clean_disabled_models(disabled_models)
            if onboarded is not None:
                self._settings.onboarded = onboarded
            self._write()
            return self._settings

    def _write(self) -> None:
        """原子写入设置文件。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        payload = {
            "provider": self._settings.provider,
            "model": self._settings.model,
            "base_url": self._settings.base_url,
            "reasoning_effort": self._settings.reasoning_effort,
            "disabled_models": self._settings.disabled_models,
            "onboarded": self._settings.onboarded,
        }
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)
