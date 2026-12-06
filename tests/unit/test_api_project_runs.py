"""项目运行只读入口：跨会话索引、详情与登记产物。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.analysis.evidence import identity
from src.api.app import create_app
from src.api.project_runs import _attempts, _stage_artifacts
from src.ui.analysis_roots import AnalysisRoots
from tests.unit.fakes import FakeAgent

_AUTH = {"Authorization": "Bearer host-token"}


def _client(monkeypatch, tmp_path: Path) -> tuple:
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    app = create_app(FakeAgent())
    app.state.analysis_roots = AnalysisRoots(
        app.state.store_factory, tmp_path, data_root=tmp_path, single_user=True
    )
    return app, TestClient(app)


def _qc_dir(tmp_path: Path, project_id: str, run_id: str) -> Path:
    directory = tmp_path / "projects" / project_id / "analysis" / "sc_qc" / run_id
    directory.mkdir(parents=True)
    return directory


def _evidence(directory: Path, artifacts: dict[str, bytes] | None = None) -> dict:
    return {
        "inputs": [],
        "artifacts": {name: identity(data) for name, data in (artifacts or {}).items()},
        "tool_version": "test",
        "input_path": str(directory / "input.h5ad"),
        "summary": {"cells": 2, "features": 3, "zero_count_cells": 0, "warnings": []},
    }


def test_project_runs_include_archived_sessions_without_paths(monkeypatch, tmp_path):
    app, client = _client(monkeypatch, tmp_path)
    store = app.state.store_factory()
    pid = store.create_project("项目")
    active = store.create_session("活动会话", pid)
    archived = store.create_session("归档会话", pid)
    store.archive_session(archived)
    first = _qc_dir(tmp_path, pid, "run-1")
    second = _qc_dir(tmp_path, pid, "run-2")
    third = _qc_dir(tmp_path, pid, "run-3")
    store.register_qc_run(active, "run-1", str(first), _evidence(first))
    store.register_qc_run(active, "run-2", str(second), _evidence(second))
    store.register_qc_run(archived, "run-3", str(third), _evidence(third))

    response = client.get(f"/api/projects/{pid}/runs", headers=_AUTH)

    assert response.status_code == 200
    data = response.json()
    assert {run["run_id"] for run in data["runs"]} == {"run-1", "run-2", "run-3"}
    assert {run["session_id"] for run in data["runs"]} == {active, archived}
    assert {run["run_id"] for run in data["runs"] if run["session_archived_at"]} == {"run-3"}
    assert all(len(run["stages"]) == 6 for run in data["runs"])
    assert str(tmp_path) not in response.text
    assert client.get("/api/projects/missing/runs", headers=_AUTH).status_code == 404


def test_run_detail_marks_invalid_root_and_keeps_history(monkeypatch, tmp_path):
    app, client = _client(monkeypatch, tmp_path)
    store = app.state.store_factory()
    pid = store.create_project("项目")
    sid = store.create_session("会话", pid)
    outside = tmp_path / "elsewhere" / "sc_qc" / "run-1"
    outside.mkdir(parents=True)
    store.register_qc_run(sid, "run-1", str(outside), _evidence(outside))
    with store._conn() as conn:
        conn.execute(
            "INSERT INTO qc_previews (preview_id, run_id, payload, status, rejected_at, reason) "
            "VALUES (?, ?, ?, 'rejected', ?, ?)",
            (
                "preview-1",
                "run-1",
                json.dumps({"preview_id": "preview-1", "params": {"n_feature_min": 10}}),
                "2026-12-01T00:00:00Z",
                "来源变化",
            ),
        )
        conn.execute(
            "INSERT INTO sc_filter_attempts (attempt_id, run_id, preview_id, binding_sha256, "
            "tool_version, directory, status, created_at) "
            "VALUES ('filter-1', 'run-1', 'preview-1', 'binding-1', '1.0.0', ?, 'interrupted', ?)",
            (str(outside / "filter-1"), "2026-12-01T00:00:01Z"),
        )

    response = client.get(f"/api/projects/{pid}/runs/{sid}/run-1", headers=_AUTH)

    assert response.status_code == 200
    detail = response.json()
    assert detail["readonly"] is True
    assert detail["blocked"]
    assert str(tmp_path) not in response.text
    filter_stage = next(stage for stage in detail["stages"] if stage["id"] == "filter")
    assert len(filter_stage["attempts"]) == 1
    assert filter_stage["execution_status"] == "interrupted"
    assert filter_stage["attempts"][0]["parameters"] == {"n_feature_min": 10}
    assert filter_stage["attempts"][0]["review"]["status"] == "invalidated"
    assert filter_stage["attempts"][0]["review"]["current"] is False
    assert filter_stage["attempts"][0]["review"]["invalidated_reason"]
    assert client.get(f"/api/projects/missing/runs/{sid}/run-1", headers=_AUTH).status_code == 404


def test_run_detail_checklist_reports_missing_and_recorded_facts(monkeypatch, tmp_path):
    app, client = _client(monkeypatch, tmp_path)
    store = app.state.store_factory()
    pid = store.create_project("项目")
    sid = store.create_session("会话", pid)
    directory = _qc_dir(tmp_path, pid, "run-1")
    store.register_qc_run(sid, "run-1", str(directory), _evidence(directory))

    first = client.get(f"/api/projects/{pid}/runs/{sid}/run-1", headers=_AUTH).json()
    items = {item["id"]: item for item in first["checklist"]}

    assert list(items) == [
        "input",
        "qc",
        "filter",
        "dimensions",
        "cluster",
        "marker",
        "background",
    ]
    assert items["input"]["status"] == "missing"
    assert items["qc"]["status"] == "missing"
    assert items["background"]["status"] == "missing"
    assert "物种" in items["background"]["detail"]

    store.save_project_background(
        pid,
        {
            "species": "human",
            "tissue": "blood",
            "research_question": "问题",
            "experimental_design": "case-control",
            "method_preferences": "",
        },
    )

    second = client.get(f"/api/projects/{pid}/runs/{sid}/run-1", headers=_AUTH).json()
    recorded = {item["id"]: item for item in second["checklist"]}

    assert recorded["background"]["status"] == "recorded"
    assert recorded["qc"]["sources"] == [{"stage": "qc", "attempt_id": "qc"}]


def test_checklist_marks_current_review_and_invalidated_history():
    from src.analysis.review_facts import ReviewFacts
    from src.api.review_checklist import build_checklist
    from src.ui.run_snapshot import RunSnapshot

    current = ReviewFacts(
        result={},
        latest={"status": "approved", "preview_id": "p1"},
        current={"status": "approved", "preview_id": "p1"},
        invalidated_reason=None,
        review_invalidated_reason=None,
        blocked=False,
    )
    stale = ReviewFacts(
        result={},
        latest={"review_id": "r1", "outcome": "accepted"},
        current=None,
        invalidated_reason=None,
        review_invalidated_reason="来源或 revision 已变化；该事实仅作历史",
        blocked=False,
    )
    run = RunSnapshot({"attempts": [{"attempt_id": "filter-1"}]})

    items = {
        item["id"]: item
        for item in build_checklist(
            run,
            current,
            {},
            {"cluster-1": stale},
            {},
            {"files": [{"name": "a.h5ad"}], "cells": 2, "warnings": []},
            {"species": "human", "tissue": "blood", "experimental_design": "case-control"},
        )
    }

    assert items["input"]["status"] == "recorded"
    assert items["qc"]["status"] == "recorded"
    assert items["filter"]["status"] == "recorded"
    assert items["cluster"]["status"] == "invalidated"
    assert "仅作历史" in items["cluster"]["detail"]
    assert items["marker"]["status"] == "missing"
    assert items["background"]["status"] == "recorded"


def test_checklist_shows_rejected_and_running_as_check_not_invalidated():
    from src.analysis.review_facts import ReviewFacts
    from src.api.review_checklist import build_checklist
    from src.ui.run_snapshot import RunSnapshot

    rejected = ReviewFacts(
        result={},
        latest={"status": "rejected", "preview_id": "p1"},
        current={"status": "rejected", "preview_id": "p1"},
        invalidated_reason=None,
        review_invalidated_reason=None,
        blocked=False,
    )
    running = ReviewFacts(
        result={},
        latest={"review_id": "r1", "outcome": "accepted"},
        current=None,
        invalidated_reason=None,
        review_invalidated_reason="来源或 revision 已变化；该事实仅作历史",
        blocked=True,
    )
    run = RunSnapshot({"attempts": [{"attempt_id": "filter-1"}]})

    items = {
        item["id"]: item
        for item in build_checklist(
            run,
            rejected,
            {},
            {"cluster-1": running},
            {},
            {"files": [], "cells": None, "warnings": []},
            None,
        )
    }

    assert items["qc"]["status"] == "check"
    assert items["filter"]["status"] == "check"
    assert items["cluster"]["status"] == "check"
    assert "运行" in items["cluster"]["detail"]
    assert items["background"]["status"] == "missing"


def test_artifact_requires_registered_identity(monkeypatch, tmp_path):
    app, client = _client(monkeypatch, tmp_path)
    store = app.state.store_factory()
    pid = store.create_project("项目")
    sid = store.create_session("会话", pid)
    directory = _qc_dir(tmp_path, pid, "run-1")
    image = directory / "qc.png"
    image.write_bytes(b"image-bytes")
    store.register_qc_run(
        sid, "run-1", str(directory), _evidence(directory, {"qc.png": b"image-bytes"})
    )
    path = f"/api/projects/{pid}/runs/{sid}/run-1/artifacts/qc/qc/qc.png"

    response = client.get(path, headers=_AUTH)

    assert response.status_code == 200
    assert response.content == b"image-bytes"
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"

    image.write_bytes(b"changed")
    assert client.get(path, headers=_AUTH).status_code == 409
    assert client.get(path.replace("qc.png", "unknown.png"), headers=_AUTH).status_code == 404


def test_detail_does_not_leak_artifacts_across_stages(monkeypatch, tmp_path):
    app, client = _client(monkeypatch, tmp_path)
    store = app.state.store_factory()
    pid = store.create_project("项目")
    sid = store.create_session("会话", pid)
    directory = _qc_dir(tmp_path, pid, "run-1")
    (directory / "qc.png").write_bytes(b"qc")
    (directory / "features.csv").write_bytes(b"feature")
    store.register_qc_run(
        sid,
        "run-1",
        str(directory),
        _evidence(directory, {"qc.png": b"qc", "features.csv": b"feature"}),
    )

    response = client.get(f"/api/projects/{pid}/runs/{sid}/run-1", headers=_AUTH)

    assert response.status_code == 200
    stages = {stage["id"]: stage for stage in response.json()["stages"]}
    qc = {item["name"]: item for item in stages["qc"]["artifacts"]}
    assert set(qc) == {"qc.png", "summary.json"}
    assert qc["qc.png"]["registered"] is True
    assert qc["summary.json"]["registered"] is False
    assert stages["filter"]["artifacts"] == []


def test_failed_cluster_attempt_does_not_project_partial_result():
    attempt = {
        "attempt_id": "cluster-failed",
        "review_id": "d1",
        "binding_sha256": "a" * 64,
        "status": "failed",
        "created_at": "2026-01-01T00:00:00Z",
        "finished_at": None,
        "source_revision": 1,
        "claim_revision": 1,
        "snapshot": {"review": {"dims": [1, 2]}},
        "result": {"status": "failed", "error": "boom"},
    }

    class _Run:
        def stage_attempts(self, stage):
            return [attempt] if stage == "cluster" else []

    entries = _attempts("cluster", _Run(), {})

    assert entries[0]["status"] == "failed"
    assert entries[0]["result"] is None


def test_completed_cluster_attempt_keeps_recorded_result_when_fact_invalid():
    attempt = {
        "attempt_id": "cluster-completed",
        "review_id": "d1",
        "binding_sha256": "a" * 64,
        "status": "completed",
        "created_at": "2026-01-01T00:00:00Z",
        "finished_at": None,
        "source_revision": 1,
        "claim_revision": 1,
        "snapshot": {"review": {"dims": [1, 2]}},
        "result": {
            "cells": 8,
            "clusters": 3,
            "cluster_sizes": {},
            "n_epochs": 1,
            "versions": {},
            "seurat_threads": 1,
        },
    }

    class _Run:
        def stage_attempts(self, stage):
            return [attempt] if stage == "cluster" else []

    entries = _attempts("cluster", _Run(), {})

    assert entries[0]["result"]["cells"] == 8
    assert "result" not in entries[0]["missing"]


def test_run_list_orders_by_last_activity(monkeypatch, tmp_path):
    app, client = _client(monkeypatch, tmp_path)
    store = app.state.store_factory()
    pid = store.create_project("项目")
    sid = store.create_session("会话", pid)
    for index, approved_at in enumerate(
        ("2026-01-01T00:00:00Z", "2026-01-03T00:00:00Z", "2026-01-02T00:00:00Z"), start=1
    ):
        run_id = f"run-{index}"
        directory = _qc_dir(tmp_path, pid, run_id)
        store.register_qc_run(sid, run_id, str(directory), _evidence(directory))
        with store._conn() as conn:
            conn.execute(
                "INSERT INTO qc_previews (preview_id, run_id, payload, status, approved_at) "
                "VALUES (?, ?, ?, 'approved', ?)",
                (
                    f"preview-{index}",
                    run_id,
                    json.dumps({"preview_id": f"preview-{index}"}),
                    approved_at,
                ),
            )

    response = client.get(f"/api/projects/{pid}/runs", headers=_AUTH)

    assert [run["run_id"] for run in response.json()["runs"]] == ["run-2", "run-3", "run-1"]


def test_non_qc_artifacts_mark_registered_and_missing_per_attempt():
    attempt = {
        "attempt_id": "filter-1",
        "result": {"artifacts": {"features.csv": identity(b"features")}},
    }

    class _Run:
        def stage_attempts(self, stage):
            return [attempt] if stage == "filter" else []

    entries = _stage_artifacts("filter", _Run())

    assert entries == [
        {
            "name": "features.csv",
            "kind": "table",
            "bytes": 8,
            "sha256": identity(b"features")["sha256"],
            "registered": True,
            "attempt_id": "filter-1",
        }
    ]


def test_stage_artifacts_keep_attempt_boundary_and_missing_names():
    attempts = [
        {
            "attempt_id": "pca-1",
            "result": {"artifacts": {"pca_diagnostics.png": identity(b"png")}},
        },
        {"attempt_id": "pca-2", "result": {"artifacts": {}}},
    ]

    class _Run:
        def stage_attempts(self, stage):
            return attempts if stage == "pca" else []

    entries = _stage_artifacts("pca", _Run())

    assert [entry["attempt_id"] for entry in entries] == ["pca-1", "pca-1", "pca-2", "pca-2"]
    assert [entry["name"] for entry in entries] == [
        "pca_diagnostics.png",
        "pca_stdev.csv",
        "pca_diagnostics.png",
        "pca_stdev.csv",
    ]
    assert entries[0]["registered"] is True
    assert entries[1]["registered"] is False
    assert all(entry["registered"] is False for entry in entries[2:])


def test_runs_route_serves_spa_index(monkeypatch, tmp_path):
    index = Path(__file__).resolve().parents[2] / "web" / "dist" / "index.html"
    if not index.is_file():
        pytest.skip("前端构建产物不存在")
    _, client = _client(monkeypatch, tmp_path)

    response = client.get("/runs")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
