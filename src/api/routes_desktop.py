"""桌面健康检查与关闭入口。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from src.api.deps import StoreDep

router = APIRouter()
desktop_router = APIRouter(prefix="/api/desktop")


@router.get("/health", include_in_schema=False)
def health() -> dict[str, str]:
    """轻量健康检查，供 Tauri 轮询；不要求宿主令牌。"""
    return {"status": "ok"}


@desktop_router.post("/shutdown")
def shutdown(request: Request) -> dict[str, str]:
    """请求 uvicorn 优雅退出；未安装钩子时返回 503。"""
    hook = getattr(request.app.state, "desktop_shutdown", None)
    if hook is None:
        raise HTTPException(status_code=503, detail="桌面关闭钩子未就绪")
    hook()
    return {"status": "shutting_down"}


@desktop_router.get("/active-runs")
def active_runs(store: StoreDep) -> dict[str, list[str]]:
    """返回所有工作区中仍在运行的分析阶段，供关闭窗口前确认。"""
    running = [
        session["title"] for session in store.list_sessions() if store.running_stage(session["id"])
    ]
    return {"active": running}
