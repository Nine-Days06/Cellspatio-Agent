"""桌面宿主契约：健康检查、令牌、CORS、端口与关闭入口。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from src.analysis.sc_qc import run_sc_qc
from src.api import auth as auth_module
from src.api import routes_upload
from src.api.app import create_app
from src.api.desktop import api_port, should_open_browser
from src.ui.session_store import SessionStore
from tests.unit.fakes import QC_HEADER, FakeAgent, fake_qc_executor

_AUTH = {"Authorization": "Bearer host-token"}


def _desktop_client(monkeypatch) -> TestClient:
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    return TestClient(create_app(FakeAgent()))


def _desktop_qc_client(tmp_path: Path, monkeypatch) -> TestClient:
    """带假 QC 执行器的桌面客户端：上传成功路径需要 workflow_manager。"""
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    agent = FakeAgent()
    agent.workflow_manager = SimpleNamespace(
        workflow_recorder=SimpleNamespace(repo_root=tmp_path),
        run_analysis_for_agent=lambda *args: {},
    )
    return TestClient(create_app(agent))


def _qc_result(output_root: Path, source: Path) -> dict:
    executor = fake_qc_executor(
        "feature_id,symbol,unique_name\nMT-X,MT-X,MT-X\nG1,G1,G1\n",
        QC_HEADER + b"c1,1,1,100,\nc2,4,2,25,\n",
    )
    result = run_sc_qc(str(source), executor, output_root)
    assert result["status"] == "needs_confirmation", result
    return result


def test_desktop_request_does_not_create_workspace(monkeypatch):
    client = _desktop_client(monkeypatch)
    before = len(SessionStore().list_workspaces())

    assert client.get("/api/sessions", headers=_AUTH).status_code == 200

    assert len(SessionStore().list_workspaces()) == before


def test_desktop_sessions_survive_past_ephemeral_ttl(monkeypatch):
    client = _desktop_client(monkeypatch)
    sid = client.post("/api/sessions", json={}, headers=_AUTH).json()["session"]["id"]

    monkeypatch.setattr(
        auth_module, "_utcnow", lambda: datetime.now(timezone.utc) + timedelta(hours=48)
    )
    response = client.get("/api/sessions", headers=_AUTH)

    assert response.status_code == 200
    assert sid in [item["id"] for item in response.json()["sessions"]]


def test_desktop_workspace_view_is_local_and_not_expired(monkeypatch):
    client = _desktop_client(monkeypatch)

    workspace = client.get("/api/workspace", headers=_AUTH).json()["workspace"]

    assert workspace["kind"] == "local"
    assert workspace["expired"] is False


def test_desktop_sees_session_from_old_workspace(monkeypatch):
    store = SessionStore()
    workspace_id = store.create_workspace(kind="ephemeral", label="旧工作区")
    store.set_workspace_root(workspace_id, "/tmp/old-workspace")
    old_store = SessionStore(workspace_id=workspace_id)
    legacy_session = old_store.create_session()

    client = _desktop_client(monkeypatch)
    response = client.get("/api/sessions", headers=_AUTH)

    assert legacy_session in [item["id"] for item in response.json()["sessions"]]


def test_desktop_upload_is_not_treated_as_admin(monkeypatch):
    client = _desktop_client(monkeypatch)
    sid = client.post("/api/sessions", json={}, headers=_AUTH).json()["session"]["id"]

    response = client.post(
        f"/api/sessions/{sid}/upload",
        files={"file": ("notes.txt", b"hello", "text/plain")},
        headers=_AUTH,
    )

    # 桌面为本地单用户，不应命中“管理账户请使用服务器本地路径”的 403；
    # 非 CSV/zip 后缀在这里返回 400。
    assert response.status_code == 400, response.text


def test_desktop_hides_login_and_server_knowledge_routes(monkeypatch):
    client = _desktop_client(monkeypatch)

    assert client.post("/api/auth/login", json={}, headers=_AUTH).status_code == 404
    assert client.post("/api/knowledge/search", json={}, headers=_AUTH).status_code == 404


def test_desktop_upload_ignores_byte_limits(tmp_path, monkeypatch):
    client = _desktop_qc_client(tmp_path, monkeypatch)
    monkeypatch.setattr(routes_upload, "MAX_FILE_BYTES", 8)
    monkeypatch.setattr(routes_upload, "MAX_REQUEST_BYTES", 8)
    sid = client.post("/api/sessions", json={}, headers=_AUTH).json()["session"]["id"]
    source = tmp_path / "counts.csv"
    source.write_text("gene,c1,c2\nMT-X,1,1\nG1,0,3\n", encoding="utf-8")
    result = _qc_result(tmp_path / "analysis" / "sc_qc", source)
    client.app.state.agent.workflow_manager.run_analysis_for_agent = lambda *args: result

    response = client.post(
        f"/api/sessions/{sid}/upload",
        files={"file": ("counts.csv", source.read_bytes(), "text/csv")},
        headers=_AUTH,
    )

    # 桌面单用户不受 8 字节单文件/单请求上限约束，Hosted 仍会在同一阈值下 413。
    assert response.status_code == 200, response.text


def test_hosted_upload_still_enforces_byte_limits(tmp_path, monkeypatch):
    monkeypatch.delenv("CELLSPATIO_DESKTOP", raising=False)
    agent = FakeAgent()
    agent.workflow_manager = SimpleNamespace(
        workflow_recorder=SimpleNamespace(repo_root=tmp_path),
        run_analysis_for_agent=lambda *args: {},
    )
    client = TestClient(create_app(agent))
    monkeypatch.setattr(routes_upload, "MAX_FILE_BYTES", 8)
    monkeypatch.setattr(routes_upload, "MAX_REQUEST_BYTES", 8)
    sid = client.post("/api/sessions", json={}).json()["session"]["id"]

    response = client.post(
        f"/api/sessions/{sid}/upload",
        files={"file": ("counts.csv", b"gene,c1,c2\nMT-X,1,1\nG1,0,3\n", "text/csv")},
    )

    assert response.status_code == 413, response.text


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
