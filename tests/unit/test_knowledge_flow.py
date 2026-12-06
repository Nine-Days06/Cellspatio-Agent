"""本地知识库端到端数据流：导入、检索、保存回答、运行记忆、切换后端与重启。"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from src.knowledge.backend import (
    RemoteKnowledgeSearchBackend,
    SearchRequest,
    SelectableKnowledgeSearchBackend,
)
from src.knowledge.local_library import LocalKnowledgeLibrary
from src.knowledge.settings import KnowledgeSettings


def test_local_flow_persists_and_remote_never_sends_private_fields(
    tmp_path: Path, monkeypatch
) -> None:
    library = LocalKnowledgeLibrary(tmp_path / "local.db")
    library.import_bytes(b"private marker document", "notes.md", project_id="p1")
    library.save_answer(question="结论", answer="本地结论", project_id="p1")
    library.add_run_summary(
        {
            "run_id": "r1",
            "project_id": "p1",
            "analysis_type": "single_cell",
            "intent": "聚类",
            "parameters": {"resolution": 0.8},
            "status": "success",
        }
    )

    settings = KnowledgeSettings(backend="local")
    remote = RemoteKnowledgeSearchBackend(type("Store", (), {"get": lambda self: settings})())
    selectable = SelectableKnowledgeSearchBackend(settings, {"local": library, "remote": remote})
    local_hit = selectable.search(SearchRequest(query="private marker"))
    assert local_hit.config["corpus"] == "local"
    assert local_hit.evidence[0]["locator"]

    assert library.search(SearchRequest(query="本地结论")).evidence
    assert library.search(SearchRequest(query="resolution", run_memory_only=True)).evidence

    reopened = LocalKnowledgeLibrary(tmp_path / "local.db")
    assert len(reopened.list_documents()) == 3

    settings.backend = "off"
    assert selectable.search(SearchRequest(query="marker")).error is not None

    settings.backend = "remote"
    settings.remote_url = "https://kb.example"
    settings.set_remote_token("kb_secret")
    sent: list[dict] = []

    def fake_post(url, **kwargs):
        sent.append(kwargs["json"])
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "status": "success",
                "evidence": [{"evidence_id": "E1", "content": "server evidence"}],
                "sources": [],
            },
        )

    monkeypatch.setattr("src.knowledge.backend.httpx.post", fake_post)
    remote_hit = selectable.search(SearchRequest(query="literature"))
    assert remote_hit.config["corpus"] == "server"
    assert set(sent[0]) == {
        "query",
        "scope",
        "max_evidence",
        "cursor",
        "sources_only",
        "source_id",
    }
    assert "notes.md" not in json.dumps(sent[0])
