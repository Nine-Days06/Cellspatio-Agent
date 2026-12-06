"""GET /api/sidebar：侧边栏状态区（知识库统计 + 环境自检 + 压缩软警告）。

所有探测都 try/except 降级：自检失败只在响应里标红，绝不阻断聊天。
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, Response

from src.api.auth import (
    create_visitor_workspace,
    set_visitor_cookie,
    workspace_context,
    workspace_expiry_view,
)
from src.api.chat_service import soft_warn_for
from src.api.deps import StoreDep
from src.config import data_root
from src.ui.session_store import SessionStore

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/status")
def status(request: Request, store: StoreDep) -> dict[str, Any]:
    """状态栏遥测：服务、模型、知识后端、磁盘与活动运行；探测失败按未知返回。"""
    agent = request.app.state.agent
    model = getattr(agent, "llm_model", None)
    configured = bool(getattr(agent, "llm_configured", False))
    settings_store = getattr(request.app.state, "knowledge_settings_store", None)
    backend = settings_store.get().backend if settings_store is not None else None
    try:
        usage = shutil.disk_usage(data_root())
        disk_free, disk_total = usage.free, usage.total
    except OSError:
        disk_free = disk_total = None
    titles: list[str] = []
    try:
        titles = [row["title"] for row in store.list_sessions() if store.running_stage(row["id"])]
    except Exception as exc:  # noqa: BLE001 - 遥测失败不影响状态栏
        logger.warning("active runs probe failed: %s", exc)
    return {
        "service": "ok",
        "model": model,
        "model_configured": configured,
        "knowledge_backend": backend,
        "disk_free": disk_free,
        "disk_total": disk_total,
        "active_runs": len(titles),
        "active_titles": titles,
    }


def _kb_stats(agent: Any) -> dict[str, Any]:
    """知识库统计；不可用或形状非法时降级为带 error 的字典。"""
    try:
        stats = agent.knowledge_client.get_statistics()
    except Exception as exc:  # noqa: BLE001 - UI 状态区容错
        logger.warning("kb statistics failed: %s", exc)
        # 异常原文可能含本地绝对路径，不回传给浏览器。
        return {"error": "知识库统计不可用", "initialized": False}
    if not isinstance(stats, dict):  # 非 dict 会让前端拿到 null 而崩
        logger.warning("kb statistics not a dict: %r", type(stats).__name__)
        return {"error": "invalid stats", "initialized": False}
    return stats


def _env_status(agent: Any) -> dict[str, Any]:
    """环境自检：Rscript 可执行文件 + 知识库目录 + Ollama 保活状态。

    四段探测各自 try/except：r_executor 缺失/config 缺失/which 失败
    一律降级成响应里的标记（rscript=None、kb_path 默认值），绝不 500。
    """
    rscript: str | None = None
    try:
        resolved = agent.r_executor._resolve_rscript()
        rscript = resolved if resolved and Path(resolved).exists() else None
    except Exception as exc:  # noqa: BLE001 - 自检失败不阻断
        logger.warning("rscript probe failed: %s", exc)
        rscript = None
    if rscript is None:
        try:
            rscript = shutil.which("Rscript")
        except Exception as exc:  # noqa: BLE001 - which 也可能抛错
            logger.warning("rscript which failed: %s", exc)
            rscript = None
    kb_path = "./knowledge_base"
    kb_ok = False
    try:
        config = getattr(agent, "config", None) or {}
        kb_path = str(config.get("knowledge_dir", "./knowledge_base"))
        kb_ok = Path(kb_path).exists()
    except Exception as exc:  # noqa: BLE001 - config 缺失/非 dict 降级默认值
        logger.warning("kb path probe failed: %s", exc)
        kb_path, kb_ok = "./knowledge_base", False
    from src.knowledge import ollama_runtime

    try:
        ollama = ollama_runtime.status()
    except Exception as exc:  # noqa: BLE001 - 自检失败不阻断
        logger.warning("ollama status failed: %s", exc)
        ollama = {"state": "error", "managed": False, "detail": str(exc)}
    # 启动模式是「配置态」，与 ollama 的「运行态」不同，故作兄弟字段而非塞进
    # ollama 里——后者三键契约被测试与前端类型锁定，不得加第 4 个键。
    try:
        from src.knowledge.ollama_runtime import start_mode

        ollama_start_mode = start_mode()
    except Exception as exc:  # noqa: BLE001 - 读不到模式不该让侧栏 500
        logger.warning("ollama start_mode failed: %s", exc)
        ollama_start_mode = "lazy"

    return {
        "rscript": rscript,
        "kb_path": kb_path,
        "kb_ok": kb_ok,
        "ollama": ollama,
        "ollama_start_mode": ollama_start_mode,
    }


def _soft_warn(store: SessionStore, session_id: str | None) -> bool:
    """按会话当前上下文判断压缩软阈值；无会话或异常一律 False。"""
    if not session_id:
        return False
    try:
        return soft_warn_for(store, session_id)
    except Exception as exc:  # noqa: BLE001 - 软警告探测失败按未触发处理
        logger.warning("soft warn probe failed: %s", exc)
        return False


@router.get("/sidebar")
def sidebar(
    request: Request,
    store: StoreDep,
    session_id: str | None = None,
) -> dict[str, Any]:
    """侧边栏状态端点：kb_stats + env + soft_warn，任何探测失败都不抛错。"""
    agent = request.app.state.agent
    return {
        "kb_stats": _kb_stats(agent),
        "env": _env_status(agent),
        "soft_warn": _soft_warn(store, session_id),
        "workspace": workspace_expiry_view(workspace_context(request)),
    }


@router.get("/workspace")
def workspace_info(request: Request) -> dict[str, Any]:
    """当前请求所属工作区：访客/账户、到期时间与剩余秒数。"""
    return {"workspace": workspace_expiry_view(workspace_context(request))}


@router.post("/workspace/new")
def new_workspace(request: Request, response: Response, store: StoreDep) -> dict[str, Any]:
    """试用入口：始终新建临时工作区并轮换 visitor cookie。"""
    workspace, token = create_visitor_workspace(store, request.app.state.repo_root)
    set_visitor_cookie(response, request, token)
    return {"workspace": workspace_expiry_view(workspace)}
