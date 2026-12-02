"""阶段摘要：只读聚合与状态投影。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.routes_stages import summarize_stages
from src.ui.run_snapshot import RunSnapshot
from tests.unit.fakes import FakeAgent

_AUTH = {"Authorization": "Bearer host-token"}


def _run(**overrides) -> RunSnapshot:
    payload = {
        "run_id": "r1",
        "created_at": "2026-12-01T00:00:00Z",
        "previews": [],
        "attempts": [],
        "pca_attempts": [],
        "dimension_reviews": [],
        "cluster_attempts": [],
        "cluster_reviews": [],
        "marker_attempts": [],
        "marker_reviews": [],
    }
    payload.update(overrides)
    return RunSnapshot.coerce(payload)


def _statuses(stages: list[dict]) -> list[str]:
    return [stage["status"] for stage in stages]


def test_no_run_reports_unknown_not_guesses() -> None:
    assert _statuses(summarize_stages(None)) == ["unknown"] * 6


def test_new_run_blocks_downstream_until_review() -> None:
    stages = summarize_stages(_run())
    assert _statuses(stages) == ["done", "pending", "blocked", "blocked", "blocked", "blocked"]


def test_filter_attempt_waits_for_approval() -> None:
    stages = summarize_stages(
        _run(attempts=[{"attempt_id": "f1", "status": "succeeded", "finished_at": "t1"}])
    )
    assert stages[1]["status"] == "review"
    assert stages[2]["status"] == "blocked"


def test_approved_filter_and_dimensions_advance_spine() -> None:
    stages = summarize_stages(
        _run(
            previews=[{"status": "approved", "approved_at": "t2"}],
            attempts=[{"attempt_id": "f1", "status": "succeeded"}],
            pca_attempts=[{"attempt_id": "p1", "status": "succeeded"}],
            dimension_reviews=[{"pca_attempt_id": "p1", "dims": [1, 2], "reviewed_at": "t3"}],
        )
    )
    assert _statuses(stages) == ["done", "done", "done", "done", "pending", "blocked"]


def test_endpoint_is_read_only_and_scoped_to_session(monkeypatch) -> None:
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    client = TestClient(create_app(FakeAgent()))

    assert client.get("/api/sessions/missing/stages", headers=_AUTH).status_code == 404

    sid = client.post("/api/sessions", json={}, headers=_AUTH).json()["session"]["id"]
    response = client.get(f"/api/sessions/{sid}/stages", headers=_AUTH)

    assert response.status_code == 200
    assert response.json()["run_id"] is None
    assert {stage["status"] for stage in response.json()["stages"]} == {"unknown"}


def test_rejected_marker_review_is_not_done() -> None:
    stages = summarize_stages(
        _run(marker_reviews=[{"marker_attempt_id": "m1", "decision": "rejected"}])
    )
    assert stages[5]["status"] != "done"


def test_failed_pca_blocks_dimensions() -> None:
    stages = summarize_stages(_run(pca_attempts=[{"attempt_id": "p1", "status": "failed"}]))
    assert stages[3]["status"] == "blocked"
