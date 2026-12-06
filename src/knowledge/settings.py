"""知识检索设置：模式与服务器地址落盘，令牌只留在进程内存。"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.config import data_root, is_local_mode

VALID_BACKENDS = ("local", "remote", "off", "server")


@dataclass
class KnowledgeSettings:
    """运行期设置；remote_token 不写入项目文件、导出或日志。"""

    backend: str
    remote_url: str = ""
    _remote_token: str = ""

    @property
    def remote_token(self) -> str:
        """返回仅存于进程内的远程令牌。"""
        return self._remote_token

    def set_remote_token(self, token: str | None) -> None:
        """更新进程内令牌；空值即清除。"""
        self._remote_token = (token or "").strip()

    def view(self) -> dict[str, Any]:
        """对外视图只暴露是否存在令牌，不回传明文。"""
        return {
            "backend": self.backend,
            "remote_url": self.remote_url,
            "has_token": bool(self._remote_token),
        }


class KnowledgeSettingsStore:
    """JSON 设置存储：只保存 backend 与 remote_url。"""

    def __init__(self, path: Path | str | None = None) -> None:
        """解析设置路径并加载落盘的后端与地址。"""
        override = os.environ.get("CELLSPATIO_KNOWLEDGE_SETTINGS", "").strip()
        self.path = Path(path or override or data_root() / "knowledge" / "settings.json")
        self._lock = threading.Lock()
        self._settings = self._load()

    def default_backend(self) -> str:
        """环境变量优先，否则本地模式用 local、服务端用 server。"""
        override = os.environ.get("CELLSPATIO_KNOWLEDGE_BACKEND", "").strip().lower()
        if override in VALID_BACKENDS:
            return override
        return "local" if is_local_mode() else "server"

    def _load(self) -> KnowledgeSettings:
        """读取 JSON；损坏或未知后端时回退默认值。"""
        backend = self.default_backend()
        remote_url = ""
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                candidate = str(payload.get("backend") or "").lower()
                if candidate in VALID_BACKENDS:
                    backend = candidate
                remote_url = str(payload.get("remote_url") or "")
        except (OSError, ValueError):
            pass
        return KnowledgeSettings(backend=backend, remote_url=remote_url)

    @property
    def settings(self) -> KnowledgeSettings:
        """返回当前设置对象（可热更新）。"""
        return self._settings

    def get(self) -> KnowledgeSettings:
        """线程安全地读取当前设置。"""
        with self._lock:
            return self._settings

    def update(
        self, *, backend: str | None = None, remote_url: str | None = None, token: str | None = None
    ) -> KnowledgeSettings:
        """更新设置；令牌只留在内存。"""
        with self._lock:
            if backend is not None:
                if backend not in VALID_BACKENDS:
                    raise ValueError("未知的知识检索后端")
                self._settings.backend = backend
            if remote_url is not None:
                self._settings.remote_url = remote_url.strip().rstrip("/")
            if token is not None:
                self._settings.set_remote_token(token)
            self._write()
            return self._settings

    def _write(self) -> None:
        """原子写入后端与地址，不包含令牌。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        payload = {
            "backend": self._settings.backend,
            "remote_url": self._settings.remote_url,
        }
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)
