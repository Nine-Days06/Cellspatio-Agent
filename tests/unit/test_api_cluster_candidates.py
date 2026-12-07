"""单簇候选：当前有效接受复核 + 本地标志物条目，只读且不含 barcode。"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from src.knowledge.qa import EvidenceRetrieval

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
def annotated(marker_ready):  # noqa: F811
    """完成 marker 执行并记录当前接受复核，再把 run 归入项目。"""
    d = marker_ready
    d.executor.execute_script.side_effect = marker_outputs
    saved = d.client.post(d.marker_path + "/execute", json=d.marker_body).json()
    d.maid = saved["attempts"][0]["attempt_id"]
    revision = d.client.get(d.marker_path).json()["revision"]
    response = d.client.post(
        f"{d.marker_path}/{d.maid}/review",
        json={"decision": "accepted", "revision": revision, "reason": "探索性接受"},
    )
    assert response.status_code == 200, response.text
    d.pid = d.store.create_project("项目")
    d.store.move_session(d.sid, d.pid)
    d.base = f"/api/projects/{d.pid}/runs/{d.sid}/{d.rid}"
    return d


@pytest.fixture
def gene(annotated):
    """该簇第一条真实 marker 符号；本地替身必须与产品输出同名才可能重叠。"""
    marker = next(
        attempt
        for attempt in annotated.store.get_qc_run(annotated.sid, annotated.rid)["marker_attempts"]
        if attempt["attempt_id"] == annotated.maid
    )
    with (Path(marker["directory"]) / "markers.csv").open(encoding="utf-8-sig") as handle:
        return next(row["symbol"] for row in csv.DictReader(handle) if row["cluster_id"] == "0")


@pytest.fixture
def rows(gene, monkeypatch):
    """本地 CellMarker 替身：同名细胞类型跨组织合并。"""
    data = (
        ("T cell", "CL:0000084", "blood", f"{gene},CD3E", "111"),
        ("T cell", "CL:0000084", "liver", gene, "333"),
        ("B cell", "CL:0000236", "blood", "MS4A1", "222"),
        ("Hepatocyte", "CL:0000182", "liver", "ALB", "444"),
    )
    monkeypatch.setattr("src.api.routes_runs.marker_rows", lambda *args, **kwargs: data)
    monkeypatch.setattr("src.api.cluster_annotations.marker_rows", lambda *args, **kwargs: data)
    return data


def _candidates(d, **params):
    query = f"marker_attempt_id={d.maid}&cluster_id=0"
    for key, value in params.items():
        query += f"&{key}={value}"
    return d.client.get(f"{d.base}/clusters/{d.cid}/candidates?{query}")


def test_top_markers_drops_unbounded_symbols_and_nonfinite_scores(monkeypatch):
    """同一清洗规则对候选、注释与预览一致：有界单行符号、有限效应量、同名取最大。"""
    from src.api import cluster_candidates

    rows = [
        {"cluster_id": "0", "symbol": "A", "avg_log2FC": "1.0"},
        {"cluster_id": "0", "symbol": "A", "avg_log2FC": "3.0"},
        {"cluster_id": "0", "symbol": "B", "avg_log2FC": "inf"},
        {"cluster_id": "0", "symbol": "C\nD", "avg_log2FC": "2.0"},
        {"cluster_id": "0", "symbol": "E" * 100, "avg_log2FC": "2.0"},
        {"cluster_id": "0", "symbol": "F", "avg_log2FC": "nan"},
        {"cluster_id": "0", "symbol": "G", "avg_log2FC": "abc"},
        {"cluster_id": "0", "symbol": "H", "avg_log2FC": "2.5"},
    ]
    monkeypatch.setattr(cluster_candidates, "verified_rows", lambda *_: rows)

    markers = cluster_candidates.top_markers({}, "0")

    assert [item["symbol"] for item in markers] == ["A", "H"]
    assert markers[0]["avg_log2FC"] == 3.0


def test_bad_marker_rows_do_not_500_candidate_or_annotation_entries(annotated, rows, monkeypatch):  # noqa: F811
    """既有候选与簇注释入口遇到脏 marker 行要降级，不得 500。"""
    from src.api import cluster_candidates
    from src.api.cluster_annotations import current_evidence_version

    d = annotated
    d.store.save_project_background(d.pid, {"species": "human", "tissue": "blood"})
    bad = [
        {"cluster_id": "0", "symbol": "X" * 80, "avg_log2FC": "inf"},
        {"cluster_id": "0", "symbol": "bad\nname", "avg_log2FC": "nan"},
        {"cluster_id": "0", "symbol": "OK", "avg_log2FC": "2.0"},
    ]
    monkeypatch.setattr(cluster_candidates, "verified_rows", lambda *_: bad)

    candidates = _candidates(d)
    assert candidates.status_code == 200, candidates.text
    assert [item["symbol"] for item in candidates.json()["markers"]] == ["OK"]

    version = current_evidence_version(
        d.store.get_qc_run(d.sid, d.rid), d.cid, d.maid, "0", "blood"
    )
    annotation = d.client.post(
        f"{d.base}/clusters/{d.cid}/annotations",
        json={
            "cluster_attempt_id": d.cid,
            "marker_attempt_id": d.maid,
            "marker_review_id": _current_review_id(d),
            "cluster_id": "0",
            "kind": "label",
            "label": "T cell",
            "reason": "来源核对",
            "evidence_version": version,
            "revision": d.client.get(d.marker_path).json()["revision"],
        },
    )
    assert annotation.status_code < 500, annotation.text


def _current_review_id(d) -> str:
    """当前接受复核 id；从预览身份取，避免读私有理由。"""
    query = f"marker_attempt_id={d.maid}&cluster_id=0"
    return d.client.get(f"{d.base}/clusters/{d.cid}/summary?{query}").json()["identity"][
        "review_id"
    ]


def test_candidates_use_local_rows_and_current_review(annotated, rows, gene):  # noqa: F811
    d = annotated
    d.store.save_project_background(
        d.pid, {"species": "human", "tissue": "blood", "experimental_design": "case-control"}
    )

    response = _candidates(d)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["review"]["decision"] == "accepted"
    assert body["blocked"] == [] and body["unknown"] is False
    assert body["evidence_version"]
    top = body["candidates"][0]
    assert top["cell_type"] == "T cell"
    assert top["matched_markers"] == [gene]
    assert top["applicable"] == "yes"
    assert top["tissues"] == ["blood", "liver"]
    assert [item["cell_type"] for item in body["candidates"]] == ["T cell"]
    assert response.headers["Cache-Control"] == "no-store"
    assert "barcode" not in response.text.lower()
    assert body["notes"] == ["文献检索未启用；候选只有本地标志物条目"]
    d.executor.execute_script.assert_called_once()


def test_candidates_block_when_current_review_is_rejected(annotated, rows):  # noqa: F811
    d = annotated
    d.store.save_project_background(d.pid, {"tissue": "blood"})
    revision = d.client.get(d.marker_path).json()["revision"]
    assert (
        d.client.post(
            f"{d.marker_path}/{d.maid}/review",
            json={"decision": "rejected", "revision": revision, "reason": "依据不足"},
        ).status_code
        == 200
    )

    body = _candidates(d).json()

    assert body["candidates"] == [] and body["unknown"] is True
    assert body["blocked"] == ["当前 marker 复核为拒绝；不能据此生成细胞类型候选"]


def test_candidates_block_without_tissue(annotated, rows):  # noqa: F811
    body = _candidates(annotated).json()

    assert body["candidates"] == []
    assert body["blocked"] and "研究背景缺少组织" in body["blocked"][0]


def test_candidates_unknown_when_no_marker_overlap(annotated, monkeypatch):  # noqa: F811
    d = annotated
    d.store.save_project_background(d.pid, {"tissue": "blood"})
    monkeypatch.setattr(
        "src.api.routes_runs.marker_rows",
        lambda *args, **kwargs: (("Neuron", "CL:0000540", "brain", "RBFOX3", "555"),),
    )
    monkeypatch.setattr(
        "src.api.cluster_annotations.marker_rows",
        lambda *args, **kwargs: (("Neuron", "CL:0000540", "brain", "RBFOX3", "555"),),
    )

    body = _candidates(d).json()

    assert body["candidates"] == [] and body["unknown"] is True
    assert body["blocked"] == [] and body["evidence_version"]


def test_candidates_guard_project_and_marker_owner(annotated, rows):  # noqa: F811
    d = annotated
    d.store.save_project_background(d.pid, {"tissue": "blood"})
    other = d.store.create_project("另一个项目")

    assert _candidates(d).status_code == 200
    assert (
        d.client.get(
            f"/api/projects/{other}/runs/{d.sid}/{d.rid}/clusters/{d.cid}/candidates"
            f"?marker_attempt_id={d.maid}&cluster_id=0"
        ).status_code
        == 404
    )
    assert (
        d.client.get(
            f"{d.base}/clusters/{d.cid}/candidates?marker_attempt_id=unknown&cluster_id=0"
        ).status_code
        == 404
    )
    assert (
        d.client.get(f"{d.base}/clusters/{d.cid}/candidates?marker_attempt_id={d.maid}").status_code
        == 422
    )
    # 旧尝试与同一聚类不匹配时拒绝，不复用其他聚类的结果。
    cluster_dir = d.store.get_qc_run(d.sid, d.rid)["cluster_attempts"][0]["directory"]
    duplicate_attempt(
        d.store,
        "sc_cluster_attempts",
        d.cid,
        "cluster-other",
        status="completed",
        binding_sha256="0" * 64,
        directory=str(Path(cluster_dir) / "other-cluster"),
    )
    duplicate_attempt(
        d.store,
        "sc_marker_attempts",
        d.maid,
        "marker-other-cluster",
        status="completed",
        binding_sha256="0" * 64,
        directory=str(
            Path(d.store.get_qc_run(d.sid, d.rid)["marker_attempts"][0]["directory"])
            / "other-cluster"
        ),
        cluster_attempt_id="cluster-other",
    )
    assert (
        d.client.get(
            f"{d.base}/clusters/{d.cid}/candidates?marker_attempt_id=marker-other-cluster"
            f"&cluster_id=0"
        ).status_code
        == 404
    )


class _Backend:
    def __init__(self, retrieval: EvidenceRetrieval) -> None:
        self.retrieval = retrieval
        self.queries: list[str] = []

    def search(self, request, reranker=None):  # noqa: ANN001, ANN201
        self.queries.append(request.query)
        return self.retrieval


def test_candidate_bundle_labels_support_and_conflict():
    from src.api.cluster_candidates import candidate_bundle

    evidence = [
        {
            "evidence_id": "E1",
            "content": "Human blood T cell populations express CD3D and CD3E.",
            "title": "T cell markers",
            "content_sha256": "a" * 64,
        },
        {
            "evidence_id": "E2",
            "content": "In this sample CD3D was not expressed by T cell subsets.",
            "title": "Negative finding",
            "content_sha256": "b" * 64,
        },
    ]
    backend = _Backend(EvidenceRetrieval(evidence=evidence, sources=[], untraceable=0, config={}))

    bundle = candidate_bundle(
        (("T cell", "CL:0000084", "blood", "CD3D,CD3E", "111"),),
        ["CD3D", "CD3E"],
        "blood",
        backend,
    )

    relations = [item["relation"] for item in bundle["candidates"][0]["evidence"]]
    assert relations == ["support", "conflict"]
    assert backend.queries and "T cell" in backend.queries[0]
    assert len(bundle["evidence_version"]) == 64


def test_candidate_bundle_flags_markers_shared_by_candidates():
    from src.api.cluster_candidates import candidate_bundle

    bundle = candidate_bundle(
        (
            ("T cell", "CL:0000084", "blood", "CD3D,CD3E", "111"),
            ("NK cell", "CL:0000623", "blood", "CD3D,NCAM1", "222"),
        ),
        ["CD3D", "NCAM1"],
        "blood",
        None,
    )

    assert any("多个候选共用 marker：CD3D" in note for note in bundle["notes"])
