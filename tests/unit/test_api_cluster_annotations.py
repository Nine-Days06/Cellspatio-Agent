"""暂定细胞类型记录：写入前重验来源，读取时区分当前与历史。"""

from __future__ import annotations

from tests.unit.test_api_cluster_candidates import annotated, gene, rows  # noqa: F401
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


def _candidates(d) -> dict:
    response = d.client.get(
        f"{d.base}/clusters/{d.cid}/candidates?marker_attempt_id={d.maid}&cluster_id=0"
    )
    assert response.status_code == 200, response.text
    return response.json()


def _body(d, **changes):
    candidate = _candidates(d)
    return {
        "cluster_attempt_id": d.cid,
        "marker_attempt_id": d.maid,
        "marker_review_id": candidate["review"]["review_id"],
        "cluster_id": "0",
        "kind": "label",
        "label": "T cell",
        "reason": "标志物与组织均相符",
        "evidence_version": candidate["evidence_version"],
        "revision": d.client.get(d.marker_path).json()["revision"],
        **changes,
    }


def _post(d, **changes):
    return d.client.post(f"{d.base}/clusters/{d.cid}/annotations", json=_body(d, **changes))


def test_label_and_unknown_are_idempotent_and_read_only(annotated, rows):  # noqa: F811
    d = annotated
    d.store.save_project_background(d.pid, {"tissue": "blood"})
    before = d.executor.execute_script.call_count
    review_before = d.client.get(d.marker_path).json()["review"]

    first = _post(d)
    assert first.status_code == 200, first.text
    again = _post(d)
    unknown = _post(d, kind="unknown", label="")

    assert (
        again.json()["annotation"]["annotation_id"] == first.json()["annotation"]["annotation_id"]
    )
    assert unknown.status_code == 200, unknown.text
    assert unknown.json()["annotation"]["label"] == "未知"
    assert d.executor.execute_script.call_count == before
    assert d.client.get(d.marker_path).json()["review"] == review_before
    listed = d.client.get(f"{d.base}/clusters/{d.cid}/annotations").json()["annotations"]
    assert [item["kind"] for item in listed] == ["label", "unknown"]
    assert all(item["current"] for item in listed)
    assert all(item["invalidated_reason"] is None for item in listed)


def test_stale_evidence_or_review_is_rejected(annotated, rows):  # noqa: F811
    d = annotated
    d.store.save_project_background(d.pid, {"tissue": "blood"})
    original = _body(d)
    assert _post(d).status_code == 200

    stale = d.client.post(
        f"{d.base}/clusters/{d.cid}/annotations", json={**original, "evidence_version": "0" * 64}
    )
    assert stale.status_code == 409
    assert "候选证据已变化" in stale.json()["detail"]

    revision = d.client.get(d.marker_path).json()["revision"]
    d.client.post(
        f"{d.marker_path}/{d.maid}/review",
        json={"decision": "rejected", "revision": revision, "reason": "复核改判"},
    )
    changed = d.client.post(f"{d.base}/clusters/{d.cid}/annotations", json=original)
    assert changed.status_code == 409
    assert "当前 marker 复核已变化" in changed.json()["detail"]
    listed = d.client.get(f"{d.base}/clusters/{d.cid}/annotations").json()["annotations"]
    assert listed[0]["current"] is False
    assert "当前没有有效的 marker 接受复核" in listed[0]["invalidated_reason"]


def test_history_is_scoped_to_cluster_attempt(annotated, rows):  # noqa: F811
    d = annotated
    d.store.save_project_background(d.pid, {"tissue": "blood"})
    assert _post(d).status_code == 200

    assert d.client.get(f"{d.base}/clusters/unknown/annotations").status_code == 404
    listed = d.client.get(f"{d.base}/clusters/{d.cid}/annotations").json()
    assert listed["cluster_attempt_id"] == d.cid
    assert len(listed["annotations"]) == 1
    other = d.client.get(f"{d.base}/clusters/{d.cid}/annotations?cluster_id=1").json()
    assert other["annotations"] == []
    same = d.client.get(f"{d.base}/clusters/{d.cid}/annotations?cluster_id=0").json()
    assert len(same["annotations"]) == 1


def test_annotation_requires_label_reason_and_tissue(annotated, rows):  # noqa: F811
    d = annotated
    d.store.save_project_background(d.pid, {"tissue": "blood"})
    original = _body(d)
    blank = d.client.post(
        f"{d.base}/clusters/{d.cid}/annotations", json={**original, "label": "  "}
    )
    assert blank.status_code == 409
    assert "暂定选择必须填写标签" in blank.json()["detail"]
    assert (
        d.client.post(
            f"{d.base}/clusters/{d.cid}/annotations", json={**original, "reason": "   "}
        ).status_code
        == 422
    )

    d.store.clear_project_background(d.pid)
    response = d.client.post(f"{d.base}/clusters/{d.cid}/annotations", json=original)
    assert response.status_code == 409
    assert "研究背景缺少组织" in response.json()["detail"]
