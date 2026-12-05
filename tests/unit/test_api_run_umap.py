"""项目运行内交互式 UMAP 与按簇 marker 候选：只读、身份绑定、不含 barcode。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

# 跨模块复用既有真实链路 fixture，pytest 只按模块命名空间解析依赖。
from tests.unit.test_sc_cluster import (  # noqa: F401
    dimensions_ready,
    execute,
    parent_ready,
    ready,
)
from tests.unit.test_sc_markers import (  # noqa: F401
    cluster_ready,
    marker_outputs,
    marker_ready,
    reviewed_source,
)
from tests.unit.test_sc_pca import duplicate_attempt


@pytest.fixture
def project_run(ready):  # noqa: F811
    """把已完成的聚类 run 归入项目，走项目级只读入口。"""
    d = ready
    state = execute(d)
    d.cid = state["attempts"][0]["attempt_id"]
    d.pid = d.store.create_project("项目")
    d.store.move_session(d.sid, d.pid)
    d.base = f"/api/projects/{d.pid}/runs/{d.sid}/{d.rid}"
    return d


def test_umap_returns_points_without_barcodes(project_run):
    d = project_run
    response = d.client.get(f"{d.base}/clusters/{d.cid}/umap")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["attempt_id"] == d.cid
    assert body["filter_attempt_id"] == d.fid
    assert body["pca_attempt_id"] == d.aid
    assert body["cells"] == 31 and body["clusters"] == 2
    assert len(body["points"]) == 31
    assert set(body["points"][0]) == {"x", "y", "cluster_id"}
    assert {row["cluster_id"] for row in body["cluster_sizes"]} == {"0", "1"}
    assert body["blocked"] == []
    assert response.headers["Cache-Control"] == "no-store"
    assert "barcode" not in response.text.lower()
    assert "c1" not in {point["cluster_id"] for point in body["points"]}
    d.executor.execute_script.assert_called_once()


def test_umap_marks_unfinished_attempt_without_rerun(project_run):
    d = project_run
    row = next(
        a for a in d.store.get_qc_run(d.sid, d.rid)["cluster_attempts"] if a["attempt_id"] == d.cid
    )
    duplicate_attempt(
        d.store,
        "sc_cluster_attempts",
        d.cid,
        "cluster-running",
        status="running",
        binding_sha256="0" * 64,
        directory=str(Path(row["directory"]).parent / "cluster-running"),
    )

    response = d.client.get(f"{d.base}/clusters/cluster-running/umap")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "running"
    assert body["points"] is None and body["cluster_sizes"] is None
    assert body["blocked"] == ["聚类尝试未完成；不会显示交互式坐标"]
    d.executor.execute_script.assert_called_once()


def test_umap_rejects_changed_coordinates(project_run):
    d = project_run
    directory = Path(
        next(
            a
            for a in d.store.get_qc_run(d.sid, d.rid)["cluster_attempts"]
            if a["attempt_id"] == d.cid
        )["directory"]
    )
    (directory / "umap_embeddings.csv").write_text("barcode,UMAP_1,UMAP_2\nc1,9,9\n")

    response = d.client.get(f"{d.base}/clusters/{d.cid}/umap")

    assert response.status_code == 409
    assert "不能用于复核" in response.json()["detail"]
    assert "9,9" not in response.text
    d.executor.execute_script.assert_called_once()


def test_umap_unknown_attempt_and_foreign_project_are_404(project_run):
    d = project_run
    assert d.client.get(f"{d.base}/clusters/unknown/umap").status_code == 404
    other = d.store.create_project("另一个项目")
    assert (
        d.client.get(
            f"/api/projects/{other}/runs/{d.sid}/{d.rid}/clusters/{d.cid}/umap"
        ).status_code
        == 404
    )


def test_umap_missing_pca_link_is_404(project_run):
    """父链缺失时明确 404，而不是静默返回空身份。"""
    d = project_run
    with d.store._conn() as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("DELETE FROM sc_pca_attempts WHERE attempt_id = ?", (d.aid,))

    response = d.client.get(f"{d.base}/clusters/{d.cid}/umap")

    assert response.status_code == 404, response.text
    assert "PCA 关联不存在" in response.json()["detail"]


def test_umap_registered_artifact_stays_consistent(marker_ready):  # noqa: F811
    """marker 阶段存在时，聚类 UMAP 仍只读自己的登记产物。"""
    d = marker_ready
    pid = d.store.create_project("项目")
    d.store.move_session(d.sid, pid)
    base = f"/api/projects/{pid}/runs/{d.sid}/{d.rid}"

    body = d.client.get(f"{base}/clusters/{d.cid}/umap").json()

    assert body["points"] and body["clusters"] == 2
    attempt = next(
        a for a in d.store.get_qc_run(d.sid, d.rid)["cluster_attempts"] if a["attempt_id"] == d.cid
    )
    data = (Path(attempt["directory"]) / "umap_embeddings.csv").read_bytes()
    assert (
        attempt["result"]["artifacts"]["umap_embeddings.csv"]["sha256"]
        == hashlib.sha256(data).hexdigest()
    )
    assert [row["cluster_id"] for row in body["cluster_sizes"]] == ["0", "1"]
    assert all(row["proportion"] > 0 for row in body["cluster_sizes"])


def test_marker_candidates_filter_by_cluster(marker_ready):  # noqa: F811
    """按簇过滤只改本次读取的 total 与 rows，不落库、不重跑。"""
    d = marker_ready
    d.executor.execute_script.side_effect = marker_outputs
    saved = d.client.post(d.marker_path + "/execute", json=d.marker_body).json()
    aid = saved["attempts"][0]["attempt_id"]

    zero = d.client.get(f"{d.marker_path}/{aid}/candidates?cluster_id=0")
    one = d.client.get(f"{d.marker_path}/{aid}/candidates?cluster_id=1")
    unfiltered = d.client.get(f"{d.marker_path}/{aid}/candidates")

    assert zero.status_code == one.status_code == 200, zero.text
    assert zero.json()["total"] == 1 and zero.json()["rows"][0]["cluster_id"] == "0"
    assert one.json()["total"] == 0 and one.json()["rows"] == []
    assert unfiltered.json()["total"] == 1
    assert (
        d.client.get(f"{d.marker_path}/{aid}/candidates?cluster_id={'9' * 33}").status_code == 422
    )
