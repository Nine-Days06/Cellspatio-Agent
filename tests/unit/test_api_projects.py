"""项目 CRUD 与会话归属端点。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.api import routes_projects
from src.api.app import create_app
from src.research_context import FIELD_NAMES
from src.ui.session_store import LEGACY_WORKSPACE_ID, SessionStore
from src.ui.store_errors import StoreError
from tests.unit.fakes import FakeAgent
from tests.unit.workspace_support import authenticate_legacy


@pytest.fixture
def client():
    client = TestClient(create_app(FakeAgent()))
    authenticate_legacy(client)
    return client


def test_project_crud(client, tmp_path):
    workdir = tmp_path / "liver"
    workdir.mkdir()
    created = client.post("/api/projects", json={"label": "肝癌项目", "root_path": str(workdir)})
    assert created.status_code == 200
    project = created.json()["project"]
    assert project["label"] == "肝癌项目"
    assert project["session_count"] == 0

    renamed = client.patch(f"/api/projects/{project['id']}", json={"label": "肝癌 2026"})
    assert renamed.json()["project"]["label"] == "肝癌 2026"

    cleared = client.patch(f"/api/projects/{project['id']}", json={"root_path": None})
    assert cleared.json()["project"]["root_path"] is None

    archived = client.patch(f"/api/projects/{project['id']}", json={"archived": True})
    assert archived.json()["project"]["archived_at"] is not None
    assert client.get("/api/projects").json()["projects"] == []
    assert (
        client.get("/api/projects?include_archived=1").json()["projects"][0]["id"] == project["id"]
    )

    client.patch(f"/api/projects/{project['id']}", json={"archived": False})
    assert client.delete(f"/api/projects/{project['id']}").status_code == 405


def test_create_project_rejects_blank_label(client):
    assert client.post("/api/projects", json={"label": "   "}).status_code == 422


def test_create_project_derives_label_from_root_path(client, tmp_path):
    workdir = tmp_path / "liver"
    workdir.mkdir()

    response = client.post("/api/projects", json={"root_path": str(workdir)})

    assert response.status_code == 200
    assert response.json()["project"]["label"] == "liver"
    assert client.post("/api/projects", json={}).status_code == 422


def test_project_root_path_must_exist_and_be_dir(client, tmp_path):
    assert (
        client.post("/api/projects", json={"label": "相对", "root_path": "data/liver"}).status_code
        == 422
    )

    missing = tmp_path / "missing"
    assert (
        client.post("/api/projects", json={"label": "缺失", "root_path": str(missing)}).status_code
        == 422
    )

    file_path = tmp_path / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    assert (
        client.post(
            "/api/projects", json={"label": "文件", "root_path": str(file_path)}
        ).status_code
        == 422
    )

    pid = client.post("/api/projects", json={"label": "项目"}).json()["project"]["id"]
    assert client.patch(f"/api/projects/{pid}", json={"root_path": str(missing)}).status_code == 422


def test_project_root_path_must_be_writable(client, tmp_path, monkeypatch):
    workdir = tmp_path / "locked"
    workdir.mkdir()
    monkeypatch.setattr(routes_projects, "writable_dir", lambda _path: False)

    response = client.post("/api/projects", json={"label": "不可写", "root_path": str(workdir)})
    assert response.status_code == 422
    assert "不可写" in response.json()["detail"]


def test_project_root_path_rejects_internal_data_dirs(client, tmp_path, monkeypatch):
    client.app.state.repo_root = tmp_path
    monkeypatch.chdir(tmp_path.parent)
    internal = tmp_path / "data" / "workspace"
    internal.mkdir(parents=True)

    response = client.post("/api/projects", json={"label": "内部目录", "root_path": str(internal)})
    assert response.status_code == 422
    assert "应用数据目录" in response.json()["detail"]


def test_project_usage_returns_readonly_summary(client):
    pid = client.post("/api/projects", json={"label": "项目"}).json()["project"]["id"]

    usage = client.get(f"/api/projects/{pid}/usage").json()
    assert usage["scope"] == "project"
    assert usage["bytes"] == 0
    assert client.get("/api/projects/nope/usage").status_code == 404


def test_delete_project_is_cli_only(client):
    pid = client.post("/api/projects", json={"label": "非空"}).json()["project"]["id"]
    client.post("/api/sessions", json={"project_id": pid})

    response = client.delete(f"/api/projects/{pid}")
    assert response.status_code == 405


def test_project_background_roundtrip_and_version(client):
    project = client.post("/api/projects", json={"label": "肝癌"}).json()["project"]
    url = f"/api/projects/{project['id']}/background"

    initial = client.get(url)
    assert initial.status_code == 200
    assert initial.json()["background"]["version"] == 0
    assert initial.json()["background"]["species"] is None

    saved = client.put(
        url,
        json={
            "species": " 人 ",
            "tissue": "肝",
            "research_question": "  ",
            "experimental_design": "10x",
            "method_preferences": None,
        },
    )
    assert saved.status_code == 200
    background = saved.json()["background"]
    assert background["version"] == 1
    assert background["species"] == "人"
    assert background["research_question"] is None

    empty = {name: None for name in FIELD_NAMES}
    updated = client.put(url, json={**empty, "species": "小鼠"})
    assert updated.json()["background"]["version"] == 2
    assert updated.json()["background"]["tissue"] is None

    reloaded = SessionStore(workspace_id=LEGACY_WORKSPACE_ID).get_project_background(project["id"])
    assert reloaded["version"] == 2
    assert reloaded["species"] == "小鼠"

    cleared = client.delete(url)
    assert cleared.status_code == 200
    assert cleared.json()["background"]["version"] == 3
    assert cleared.json()["background"]["species"] is None


def test_project_background_rejects_oversize_and_surrogate(client):
    project = client.post("/api/projects", json={"label": "肝癌"}).json()["project"]
    url = f"/api/projects/{project['id']}/background"
    assert client.put(url, json={"species": "x" * 2001}).status_code == 422

    with pytest.raises(ValidationError):
        routes_projects.ProjectBackgroundRequest(species="\ud800")


def test_project_background_rejects_missing_and_archived(client):
    assert client.get("/api/projects/missing/background").status_code == 404
    project = client.post("/api/projects", json={"label": "肝癌"}).json()["project"]
    client.patch(f"/api/projects/{project['id']}", json={"archived": True})
    url = f"/api/projects/{project['id']}/background"
    assert client.get(url).status_code == 409
    assert client.put(url, json={"species": "人"}).status_code == 409
    assert client.delete(url).status_code == 409


def test_project_background_cascades_with_project(client):
    project = client.post("/api/projects", json={"label": "空项目"}).json()["project"]
    url = f"/api/projects/{project['id']}/background"
    client.put(url, json={"species": "人"})
    store = SessionStore(workspace_id=LEGACY_WORKSPACE_ID)
    store.delete_project(project["id"])
    with pytest.raises(Exception) as exc:
        store.get_project_background(project["id"])
    assert getattr(exc.value, "kind", None) == "not_found"


def test_project_background_rejects_foreign_workspace(client):
    project = client.post("/api/projects", json={"label": "私密"}).json()["project"]
    other = SessionStore(workspace_id="another-workspace")

    with pytest.raises(StoreError) as excinfo:
        other.get_project_background(project["id"])

    assert excinfo.value.kind == "forbidden"


def test_clear_unsaved_background_starts_at_version_one(client):
    project = client.post("/api/projects", json={"label": "空背景"}).json()["project"]
    url = f"/api/projects/{project['id']}/background"

    cleared = client.delete(url)

    assert cleared.status_code == 200
    assert cleared.json()["background"]["version"] == 1


def test_background_preview_only_includes_selected_fields_and_keeps_history(client):
    project = client.post("/api/projects", json={"label": "肝癌"}).json()["project"]
    pid = project["id"]
    client.put(
        f"/api/projects/{pid}/background",
        json={
            "species": "人",
            "tissue": "肝",
            "research_question": "比较两组",
            "experimental_design": None,
            "method_preferences": None,
        },
    )
    session = client.post("/api/sessions", json={"project_id": pid}).json()["session"]

    preview = client.post(
        f"/api/projects/{pid}/background/preview",
        json={"fields": ["species", "research_question"]},
    )
    assert preview.status_code == 200
    body = preview.json()
    assert body["version"] == 1
    assert "物种：人" in body["text"]
    assert "比较两组" in body["text"]
    assert "肝" not in body["text"]
    assert body["recipient"]["model"] == "fake-model"
    assert client.get(f"/api/sessions/{session['id']}/messages").json()["messages"] == []

    empty = client.post(f"/api/projects/{pid}/background/preview", json={"fields": []})
    assert empty.json()["text"] == ""
    assert (
        client.post(
            f"/api/projects/{pid}/background/preview", json={"fields": ["bogus"]}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/projects/{pid}/background/preview", json={"fields": ["experimental_design"]}
        ).status_code
        == 422
    )


def test_background_preview_rejects_archived_project(client):
    project = client.post("/api/projects", json={"label": "肝癌"}).json()["project"]
    client.patch(f"/api/projects/{project['id']}", json={"archived": True})
    response = client.post(f"/api/projects/{project['id']}/background/preview", json={"fields": []})
    assert response.status_code == 409


def test_background_save_and_preview_do_not_call_model(client):
    class NoCall:
        def create(self, **_kwargs):
            raise AssertionError("研究背景保存/预览不应调用模型")

    client.app.state.agent.llm_client = NoCall()
    project = client.post("/api/projects", json={"label": "离线"}).json()["project"]
    url = f"/api/projects/{project['id']}/background"

    assert client.put(url, json={"species": "人"}).status_code == 200
    assert client.post(f"{url}/preview", json={"fields": ["species"]}).status_code == 200
