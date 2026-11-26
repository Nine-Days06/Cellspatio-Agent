"""知识库路由：导入、列表、删除、清空与设置读写。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.knowledge.backend import LocalKnowledgeSearchBackend
from src.knowledge.local_library import LocalKnowledgeLibrary
from src.knowledge.settings import KnowledgeSettingsStore
from src.knowledge.tokens import KnowledgeTokenStore
from tests.unit.fakes import FakeAgent


def _client(tmp_path: Path, monkeypatch) -> TestClient:
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    agent = FakeAgent()
    agent.knowledge_library = LocalKnowledgeLibrary(tmp_path / "local.db")
    agent.knowledge_settings_store = KnowledgeSettingsStore(tmp_path / "settings.json")
    return TestClient(create_app(agent), headers={"Authorization": "Bearer host-token"})


def test_library_import_list_delete_clear(tmp_path: Path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    response = client.post(
        "/api/knowledge/library/import",
        files={"file": ("notes.md", b"# PBMC\nsingle cell notes", "text/markdown")},
        data={"project_id": "p1"},
    )
    assert response.status_code == 200
    document = response.json()["document"]
    assert document["title"] == "notes.md"
    assert document["project_id"] == "p1"

    listed = client.get("/api/knowledge/library").json()
    assert listed["stats"]["documents"] == 1
    assert listed["documents"][0]["doc_id"] == document["doc_id"]

    assert client.delete(f"/api/knowledge/library/{document['doc_id']}").status_code == 200
    assert client.get("/api/knowledge/library").json()["stats"]["documents"] == 0

    client.post(
        "/api/knowledge/library/import",
        files={"file": ("again.txt", b"another note", "text/plain")},
    )
    assert client.post("/api/knowledge/library/clear").status_code == 200
    assert client.get("/api/knowledge/library").json()["stats"]["documents"] == 0


def test_settings_are_masked(tmp_path: Path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    response = client.put(
        "/api/knowledge/settings",
        json={"backend": "remote", "remote_url": "https://kb.example", "token": "kb_secret"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body == {"backend": "remote", "remote_url": "https://kb.example", "has_token": True}
    assert client.get("/api/knowledge/settings").json() == body
    assert "kb_secret" not in (tmp_path / "settings.json").read_text(encoding="utf-8")


def test_saved_answer_becomes_local_document(tmp_path: Path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    response = client.post(
        "/api/knowledge/library/save-answer",
        json={
            "question": "如何解释聚类",
            "answer": "结合 marker 与 QC 复核。",
            "citations": [{"title": "PBMC notes", "evidence_id": "E1"}],
        },
    )
    assert response.status_code == 200
    assert response.json()["document"]["source_kind"] == "saved_answer"
    listed = client.get("/api/knowledge/library").json()
    assert listed["stats"]["documents"] == 1


def test_server_search_requires_token_and_rate_limits(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("CELLSPATIO_DESKTOP", raising=False)
    library = LocalKnowledgeLibrary(tmp_path / "local.db")
    library.import_bytes(b"shared literature marker", "paper.txt")
    agent = FakeAgent()
    agent.server_knowledge_backend = LocalKnowledgeSearchBackend(library)
    tokens = KnowledgeTokenStore(tmp_path / "tokens.db")
    _, token = tokens.create("test", per_minute=1)
    monkeypatch.setenv("CELLSPATIO_KNOWLEDGE_TOKENS_DB", str(tmp_path / "tokens.db"))
    client = TestClient(create_app(agent))

    body = {"query": "shared", "scope": "answer"}
    assert client.post("/api/knowledge/search", json=body).status_code == 401
    headers = {"Authorization": f"Bearer {token}"}
    first = client.post("/api/knowledge/search", json=body, headers=headers)
    assert first.status_code == 200
    assert first.json()["evidence"]
    assert client.post("/api/knowledge/search", json=body, headers=headers).status_code == 429

    for document in library.list_documents():
        assert "path" not in document
    assert "paper.txt" not in str(library.stats())
