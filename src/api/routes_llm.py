"""桌面端模型设置接口：读取/保存供应商与模型、测试连接，并热切换生效。"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from src.llm_settings import PRESETS, build_llm_client, find_preset

router = APIRouter(prefix="/api/llm", tags=["llm"])
logger = logging.getLogger(__name__)


class SettingsBody(BaseModel):
    """保存模型设置；api_key 只在本次请求内使用，不落盘。"""

    provider: str
    model: str = ""
    base_url: str = ""
    api_key: str | None = None
    reasoning_effort: str | None = None
    disabled_models: dict[str, list[str]] | None = None
    onboarded: bool | None = None


class TestBody(BaseModel):
    """测试一次最小补全请求。"""

    provider: str
    model: str = ""
    base_url: str = ""
    api_key: str = ""


class ClearKeyBody(BaseModel):
    """清除指定供应商的 Key；缺省清空全部。"""

    provider: str | None = None


def _agent(request: Request) -> Any:
    """取应用持有的 agent；缺失即 404。"""
    agent = getattr(request.app.state, "agent", None)
    if agent is None:
        raise HTTPException(status_code=404, detail="模型设置不可用")
    return agent


def _store(request: Request) -> Any:
    """取模型设置存储；非桌面或未初始化时 404。"""
    store = getattr(request.app.state, "llm_settings_store", None)
    if store is None:
        raise HTTPException(status_code=404, detail="模型设置不可用")
    return store


def _view(request: Request) -> dict[str, Any]:
    """对外视图：不回传密钥，只回显是否已配置。"""
    settings = _store(request).get()
    agent = _agent(request)
    catalog = getattr(request.app.state, "model_catalog", None)
    connected = set(getattr(agent, "connected_providers", lambda: [])())
    return {
        "provider": settings.provider,
        "model": settings.model,
        "base_url": settings.base_url,
        "reasoning_effort": settings.reasoning_effort,
        "disabled_models": settings.disabled_models,
        "onboarded": settings.onboarded,
        "configured": bool(getattr(agent, "llm_configured", False)),
        "connected": sorted(connected),
        "presets": [_preset_view(preset, catalog, connected) for preset in PRESETS],
    }


def _preset_view(preset: dict[str, Any], catalog: Any, connected: set[str]) -> dict[str, Any]:
    """模型对象化：目录有数据用目录，否则回退静态清单（无档位）。"""
    models = catalog.models_for(preset["id"]) if catalog is not None else None
    if not models:
        models = [
            {
                "id": name,
                "name": name,
                "efforts": [],
                "effort_param": preset.get("effort_param", ""),
            }
            for name in preset.get("models", [])
        ]
    return {
        "id": preset["id"],
        "label": preset["label"],
        "client": preset["client"],
        "base_url": preset["base_url"],
        "effort_param": preset.get("effort_param", ""),
        "models": models,
        "connected": preset["id"] in connected,
    }


def _validate_disabled(
    disabled: dict[str, list[str]],
    presets: list[dict[str, Any]],
    connected: set[str],
    existing: dict[str, list[str]],
    provider: str,
    model: str,
    api_key: str,
) -> None:
    """新增禁用项只允许已连接供应商下真实存在的模型；旧项允许跨连接保留。"""
    allowed = {preset["id"]: [item["id"] for item in preset["models"]] for preset in presets}
    connected = set(connected)
    if api_key.strip():
        connected.add(provider)
    for target, ids in disabled.items():
        known = set(existing.get(target, []))
        added = [item for item in ids if item not in known]
        if added and target not in connected:
            raise HTTPException(status_code=400, detail=f"供应商 {target} 未连接")
        unknown = next((item for item in added if item not in allowed.get(target, [])), "")
        if unknown:
            raise HTTPException(status_code=400, detail=f"模型不存在：{unknown}")
    target_model = model.strip() or next(
        iter((find_preset(provider) or {}).get("models") or []), ""
    )
    if target_model and target_model in disabled.get(provider, []):
        raise HTTPException(status_code=400, detail="请先切换模型，再禁用当前模型")


def _model_efforts(presets: list[dict[str, Any]], provider: str, model: str) -> list[str]:
    """取当前模型声明的强度档位；找不到模型时视为无档位。"""
    if not model:
        model = next(iter((find_preset(provider) or {}).get("models") or []), "")
    for preset in presets:
        if preset["id"] != provider:
            continue
        for item in preset["models"]:
            if item["id"] == model:
                return list(item.get("efforts") or [])
    return []


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    """读取当前模型设置与供应商预设。"""
    return _view(request)


@router.put("/settings")
def update_settings(request: Request, body: SettingsBody) -> dict[str, Any]:
    """保存并立即热切换模型；密钥不写文件。"""
    agent = _agent(request)
    store = _store(request)
    if not hasattr(agent, "apply_llm"):
        raise HTTPException(status_code=400, detail="当前进程不支持热切换模型")
    provided_key = (body.api_key or "").strip()
    model_name = body.model.strip()
    catalog = getattr(request.app.state, "model_catalog", None)
    connected = set(getattr(agent, "connected_providers", lambda: [])())
    presets = [_preset_view(preset, catalog, connected) for preset in PRESETS]
    if body.disabled_models is not None:
        _validate_disabled(
            body.disabled_models,
            presets,
            connected,
            store.get().disabled_models,
            body.provider,
            model_name,
            provided_key,
        )
    # 缺省时也按新模型归一，避免设置页切模型后把旧档位写下去。
    effort = (
        body.reasoning_effort if body.reasoning_effort is not None else store.get().reasoning_effort
    )
    effort = effort.strip()
    if effort and effort not in _model_efforts(presets, body.provider, model_name):
        effort = ""
    applied = True
    try:
        # 未重填 Key 时由 agent 复用环境里的已保存 Key，保证换供应商/模型也能热切换。
        agent.apply_llm(
            body.provider,
            model_name,
            body.base_url,
            provided_key,
            reasoning_effort=effort,
        )
    except ValueError as exc:
        # 没填新 Key 且环境里也没有时，仍保存选择并标记未配置；界面会提示补 Key。
        if provided_key:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        applied = False
        agent.llm_configured = False
    model = getattr(agent, "llm_model", model_name) if applied else model_name
    store.save(
        provider=body.provider,
        model=model,
        base_url=body.base_url,
        reasoning_effort=effort,
        disabled_models=body.disabled_models,
        onboarded=body.onboarded,
    )
    return _view(request)


@router.post("/test")
def test_connection(request: Request, body: TestBody) -> dict[str, Any]:
    """用给定参数发一次最小补全，验证密钥与地址可用。"""
    agent = _agent(request)
    provider_keys = getattr(agent, "llm_api_keys", {})
    api_key = (
        body.api_key or provider_keys.get(body.provider, "") or getattr(agent, "llm_api_key", "")
    )
    try:
        client, model = build_llm_client(body.provider, body.model, body.base_url, api_key)
        client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "ping"}],
            max_tokens=1,
        )
    except Exception as exc:  # noqa: BLE001 - 测试失败要原样回界面
        logger.warning("LLM connection test failed: %s", type(exc).__name__)
        message = str(exc)
        for secret in (
            body.api_key,
            provider_keys.get(body.provider, ""),
            getattr(agent, "llm_api_key", ""),
        ):
            if secret:
                message = message.replace(secret, "***")
        return {"ok": False, "error": message}
    return {"ok": True, "error": ""}


@router.post("/clear-key")
def clear_key(request: Request, body: ClearKeyBody | None = None) -> dict[str, Any]:
    """清空内存映射中的 Key；已建立的客户端保留到下次切换。"""
    agent = _agent(request)
    if hasattr(agent, "clear_llm_key"):
        agent.clear_llm_key(body.provider if body else None)
    return _view(request)
