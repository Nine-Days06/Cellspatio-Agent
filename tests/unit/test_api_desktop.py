"""桌面宿主契约：健康检查、令牌、CORS、端口与关闭入口。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.desktop import api_port, should_open_browser
from tests.unit.fakes import FakeAgent


def _desktop_client(monkeypatch) -> TestClient:
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    return TestClient(create_app(FakeAgent()))


def test_health_is_open_and_api_requires_token(monkeypatch):
    client = _desktop_client(monkeypatch)

    assert client.get("/health").status_code == 200
    assert client.get("/api/sessions").status_code == 401
    assert client.get("/api/sessions", headers={"Authorization": "Bearer wrong"}).status_code == 401
    response = client.get("/api/sessions", headers={"Authorization": "Bearer host-token"})
    assert response.status_code == 200


def test_desktop_cors_allows_only_configured_origins(monkeypatch):
    client = _desktop_client(monkeypatch)
    headers = {
        "Origin": "http://tauri.localhost",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization",
    }

    preflight = client.options("/api/sessions", headers=headers)
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://tauri.localhost"
    assert preflight.headers["access-control-allow-credentials"] == "true"

    blocked = client.get(
        "/api/sessions",
        headers={
            "Origin": "https://evil.example",
            "Authorization": "Bearer host-token",
        },
    )
    assert blocked.status_code == 200
    assert "access-control-allow-origin" not in blocked.headers


def test_shutdown_calls_hook_only_with_token(monkeypatch):
    client = _desktop_client(monkeypatch)
    called: list[bool] = []
    client.app.state.desktop_shutdown = lambda: called.append(True)

    assert client.post("/api/desktop/shutdown").status_code == 401
    response = client.post(
        "/api/desktop/shutdown",
        headers={"Authorization": "Bearer host-token"},
    )
    assert response.status_code == 200
    assert response.json() == {"status": "shutting_down"}
    assert "set-cookie" not in response.headers
    assert called == [True]


def test_active_runs_is_empty_without_analysis(monkeypatch):
    client = _desktop_client(monkeypatch)

    response = client.get(
        "/api/desktop/active-runs",
        headers={"Authorization": "Bearer host-token"},
    )

    assert response.status_code == 200
    assert response.json() == {"active": []}


def test_desktop_port_and_browser_flags(monkeypatch):
    monkeypatch.delenv("CELLSPATIO_PORT", raising=False)
    assert api_port() == 8600
    monkeypatch.setenv("CELLSPATIO_PORT", "9123")
    assert api_port() == 9123
    monkeypatch.setenv("CELLSPATIO_PORT", "70000")
    assert api_port() == 8600
    monkeypatch.setenv("CELLSPATIO_PORT", "not-a-port")
    assert api_port() == 8600

    monkeypatch.delenv("CELLSPATIO_DESKTOP", raising=False)
    monkeypatch.delenv("CELLSPATIO_NO_BROWSER", raising=False)
    assert should_open_browser() is True
    monkeypatch.setenv("CELLSPATIO_NO_BROWSER", "1")
    assert should_open_browser() is False
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    assert should_open_browser() is False


def test_hosted_app_does_not_expose_desktop_control_endpoints(monkeypatch):
    monkeypatch.delenv("CELLSPATIO_DESKTOP", raising=False)
    monkeypatch.delenv("CELLSPATIO_HOST_TOKEN", raising=False)
    client = TestClient(create_app(FakeAgent()))

    assert client.get("/health").status_code == 200
    assert client.get("/api/desktop/active-runs").status_code == 404
    assert client.post("/api/desktop/shutdown").status_code in (404, 405)
