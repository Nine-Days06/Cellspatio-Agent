"""状态栏遥测端点：字段齐全、未知值降级、不因探测失败 500。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.api.app import create_app

_AUTH = {"Authorization": "Bearer host-token"}


class FakeAgent:
    """最小 agent：只提供状态栏读取的模型字段。"""

    llm_model = "glm-4.6"
    llm_configured = True


def test_status_reports_known_values(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    monkeypatch.setenv("CELLSPATIO_DATA_DIR", str(tmp_path))
    client = TestClient(create_app(FakeAgent()))

    response = client.get("/api/status", headers=_AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "ok"
    assert body["model"] == "glm-4.6"
    assert body["model_configured"] is True
    assert body["active_runs"] == 0
    assert body["active_titles"] == []
    assert body["disk_free"] > 0
    assert body["disk_total"] > 0


def test_status_unknown_model_without_llm(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    monkeypatch.setenv("CELLSPATIO_DATA_DIR", str(tmp_path))

    class NoLlm:
        """没有任何模型字段的 agent，应降级为未知而不是猜测。"""

    body = TestClient(create_app(NoLlm())).get("/api/status", headers=_AUTH).json()

    assert body["model"] is None
    assert body["model_configured"] is False
