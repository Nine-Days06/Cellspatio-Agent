"""桌面宿主契约：端口、令牌、CORS 与启动行为。"""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import Iterable

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8600
PORT_ENV = "CELLSPATIO_PORT"
TOKEN_ENV = "CELLSPATIO_HOST_TOKEN"
ORIGINS_ENV = "CELLSPATIO_DESKTOP_ORIGINS"

# Tauri v2: Windows uses http://tauri.localhost, macOS/Linux use tauri://localhost.
_DEFAULT_ORIGINS = (
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


def desktop_mode() -> bool:
    """是否由 Tauri 桌面宿主启动。"""
    return os.environ.get("CELLSPATIO_DESKTOP", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def desktop_token() -> str:
    """读取每次启动轮换的宿主令牌；为空时拒绝所有 /api 请求。"""
    return os.environ.get(TOKEN_ENV, "").strip()


def desktop_origins() -> list[str]:
    """返回精确 CORS 白名单；忽略通配符与空项。"""
    raw = os.environ.get(ORIGINS_ENV, "")
    items: Iterable[str] = raw.split(",") if raw.strip() else _DEFAULT_ORIGINS
    origins = [item.strip().rstrip("/") for item in items if item.strip()]
    if "*" in origins:
        logger.warning("ignoring wildcard in %s", ORIGINS_ENV)
        origins = [item for item in origins if item != "*"]
    return origins


def api_port(default: int = DEFAULT_PORT) -> int:
    """读取桌面宿主选定的 TCP 端口；非法值回退默认端口。"""
    raw = os.environ.get(PORT_ENV, "").strip()
    if not raw:
        return default
    try:
        port = int(raw)
    except ValueError:
        logger.warning("invalid %s=%r, fall back to %s", PORT_ENV, raw, default)
        return default
    if not 1 <= port <= 65535:
        logger.warning("out-of-range %s=%s, fall back to %s", PORT_ENV, port, default)
        return default
    return port


def should_open_browser() -> bool:
    """桌面模式与显式 NO_BROWSER 都不自动开浏览器。"""
    if desktop_mode():
        return False
    raw = os.environ.get("CELLSPATIO_NO_BROWSER", "").strip().lower()
    return raw not in ("1", "true", "yes", "on")


class DesktopTokenMiddleware:
    """桌面模式校验 Authorization Bearer；/health 与预检请求放行。"""

    def __init__(self, app: ASGIApp, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """未通过校验时直接返回 401，不进入工作区或业务路由。"""
        if scope["type"] != "http":  # pragma: no cover - lifespan/websocket 不走 HTTP
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        method = scope.get("method", "")
        protected = path == "/api" or path.startswith("/api/")
        if method == "OPTIONS" or not protected:
            await self.app(scope, receive, send)
            return
        provided = Headers(scope=scope).get("authorization", "")
        expected = f"Bearer {self.token}"
        if not self.token or not secrets.compare_digest(provided, expected):
            response = JSONResponse(
                {"detail": "桌面宿主令牌无效或缺失"},
                status_code=401,
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
