"""项目研究背景的 API 侧编排：选择校验、一次性文本与预览响应。"""

from __future__ import annotations

from typing import Any

from src.config import LLM_PROVIDER
from src.research_context import FIELD_NAMES, build_text
from src.ui.session_store import SessionStore


class ResearchContextConflict(ValueError):
    """选择与当前项目状态不一致，调用方应要求重新预览。"""


class ResearchContextInvalid(ValueError):
    """请求本身不合法（未知字段或字段无内容）。"""


def resolve_text(
    store: SessionStore,
    session: dict[str, Any],
    project_id: str | None,
    version: int | None,
    fields: list[str] | None,
) -> str | None:
    """按会话项目与版本重新组装；不一致抛 ``ResearchContextConflict``。"""
    if project_id is None:
        return None
    if not session.get("project_id") or session["project_id"] != project_id:
        raise ResearchContextConflict("会话项目已变化，请重新预览研究背景")
    background = store.get_project_background(project_id)
    if background["version"] != version:
        if not any(background.get(name) for name in FIELD_NAMES):
            raise ResearchContextConflict("研究背景已删除，请重新预览")
        raise ResearchContextConflict("研究背景版本已变化，请重新预览")
    selected = _fields(fields or [])
    if any(not background.get(name) for name in selected):
        raise ResearchContextConflict("研究背景字段已删除，请重新预览")
    return build_text(background, selected)


def preview_response(
    project_id: str,
    background: dict[str, Any],
    fields: list[str],
    settings: Any,
    agent: Any,
) -> dict[str, Any]:
    """预览顶层响应；接收方按已保存设置与环境默认回退。"""
    selected = _fields(fields)
    if any(not background.get(name) for name in selected):
        raise ResearchContextInvalid("选中的字段没有内容，请先保存研究背景")
    return {
        "project_id": project_id,
        "version": background["version"],
        "fields": selected,
        "text": build_text(background, selected),
        "recipient": recipient(settings, agent),
    }


def recipient(settings: Any, agent: Any) -> dict[str, str]:
    """本轮实际接收方；设置缺失时回退环境默认与运行时模型名。"""
    return {
        "provider": getattr(settings, "provider", "") or LLM_PROVIDER,
        "model": getattr(settings, "model", "") or getattr(agent, "llm_model", "") or "",
    }


def _fields(fields: list[str]) -> list[str]:
    """去重并拒绝未知字段。"""
    selected = list(dict.fromkeys(fields))
    if any(name not in FIELD_NAMES for name in selected):
        raise ResearchContextInvalid("存在未知的研究背景字段")
    return selected
