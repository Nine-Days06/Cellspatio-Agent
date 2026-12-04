"""models.dev 模型目录：24 小时缓存、后台刷新、失败回退静态预设。"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src.config import data_root
from src.llm_settings import PRESETS

logger = logging.getLogger(__name__)

MODELS_DEV_URL = "https://models.dev/api.json"
CACHE_TTL_SECONDS = 24 * 60 * 60
_FETCH_TIMEOUT_SECONDS = 10
_CACHE_VERSION = 2


def _reasoning(model: dict[str, Any]) -> tuple[list[str], str]:
    """把 models.dev 的能力声明转成档位数组与参数样式。"""
    options = model.get("reasoning_options")
    if isinstance(options, dict):
        options = [options]
    for option in options or []:
        if not isinstance(option, dict):
            continue
        if option.get("type") == "effort" and option.get("values"):
            return [str(value) for value in option["values"]], "reasoning_effort"
        if option.get("type") == "toggle":
            return ["on"], "thinking"
    return [], ""


def build_catalog(payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """裁剪全量 models.dev 数据，只保留本项目预设供应商。"""
    catalog: dict[str, list[dict[str, Any]]] = {}
    for preset in PRESETS:
        dev_id = preset.get("models_dev_id")
        provider = payload.get(dev_id) if dev_id else None
        if not isinstance(provider, dict):
            continue
        models: list[dict[str, Any]] = []
        for model_id, model in (provider.get("models") or {}).items():
            if not isinstance(model, dict):
                continue
            modalities = model.get("modalities")
            outputs = modalities.get("output") if isinstance(modalities, dict) else None
            if isinstance(outputs, list) and outputs and "text" not in outputs:
                continue
            efforts, effort_param = _reasoning(model)
            # 智谱客户端只接受 thinking 开关，目录里的 effort 档位无法透传。
            if efforts and preset.get("effort_param") == "thinking":
                efforts, effort_param = ["on"], "thinking"
            models.append(
                {
                    "id": str(model.get("id") or model_id),
                    "name": str(model.get("name") or model_id),
                    "efforts": efforts,
                    "effort_param": effort_param,
                }
            )
        if models:
            catalog[preset["id"]] = models
    return catalog


class ModelCatalog:
    """启动时读缓存，过期才在守护线程拉取；请求路径从不等待网络。"""

    def __init__(
        self,
        path: Path | None = None,
        *,
        url: str = MODELS_DEV_URL,
        ttl: int = CACHE_TTL_SECONDS,
        fetcher: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self.path = Path(path) if path is not None else data_root() / "models_dev.json"
        self._url = url
        self._ttl = ttl
        self._fetcher = fetcher or self._http_get
        self._lock = threading.Lock()
        self._providers: dict[str, list[dict[str, Any]]] = {}
        self._fetched_at = 0.0
        self._load_cache()

    def models_for(self, provider: str) -> list[dict[str, Any]] | None:
        """返回缓存模型；没有缓存（或拉取失败）时调用方回退静态清单。"""
        with self._lock:
            models = self._providers.get(provider)
        return list(models) if models else None

    def refresh_in_background(self) -> None:
        """缓存过期时起守护线程刷新，不阻塞请求。"""
        if not self._stale():
            return
        threading.Thread(target=self.refresh_now, name="models-dev-refresh", daemon=True).start()

    def refresh_now(self) -> bool:
        """同步刷新一次；失败保持旧缓存并返回 False。"""
        try:
            providers = build_catalog(self._fetcher(self._url))
        except Exception as exc:  # noqa: BLE001 - 离线必须回退，刷新线程不能崩
            logger.warning("models.dev refresh failed: %s", type(exc).__name__)
            return False
        if not providers:
            return False
        fetched_at = time.time()
        with self._lock:
            self._providers = providers
            self._fetched_at = fetched_at
        self._write_cache(providers, fetched_at)
        return True

    def _stale(self) -> bool:
        with self._lock:
            fetched_at = self._fetched_at
        return time.time() - fetched_at >= self._ttl

    def _load_cache(self) -> None:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError, AttributeError):
            return
        if not isinstance(payload, dict) or payload.get("version") != _CACHE_VERSION:
            return
        providers = payload.get("providers")
        if not isinstance(providers, dict):
            return
        # 旧版缓存没有版本号；升级后丢弃，等后台刷新，避免带出非文本模型。
        self._providers = {
            provider: [model for model in models if isinstance(model, dict) and model.get("id")]
            for provider, models in providers.items()
            if isinstance(provider, str) and isinstance(models, list)
        }
        try:
            self._fetched_at = float(payload.get("fetched_at") or 0)
        except (TypeError, ValueError):
            self._fetched_at = 0

    def _write_cache(self, providers: dict[str, list[dict[str, Any]]], fetched_at: float) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(
                json.dumps(
                    {
                        "version": _CACHE_VERSION,
                        "fetched_at": fetched_at,
                        "providers": providers,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            temp.replace(self.path)
        except OSError as exc:
            logger.warning("models.dev cache write failed: %s", type(exc).__name__)

    @staticmethod
    def _http_get(url: str) -> dict[str, Any]:
        with urllib.request.urlopen(url, timeout=_FETCH_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
