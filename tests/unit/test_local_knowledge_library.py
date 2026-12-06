"""本地知识库：导入、检索、项目过滤、运行记忆隔离与清空。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.knowledge.backend import SearchRequest
from src.knowledge.local_library import LibraryError, LocalKnowledgeLibrary, summarize_execution


def _library(tmp_path: Path) -> LocalKnowledgeLibrary:
    return LocalKnowledgeLibrary(tmp_path / "local.db")


def _pdf_bytes(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n".encode()
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(output)


def test_import_search_and_project_filter(tmp_path: Path) -> None:
    library = _library(tmp_path)
    document = library.import_bytes(
        b"human PBMC single cell clustering notes\x00",
        "notes.md",
        project_id="p1",
        mime_type="text/markdown",
    )
    assert document["mime_type"] == "text/markdown"
    assert document["indexed_at"]
    library.import_bytes(b"spatial transcriptomics review", "survey.txt", project_id="p2")

    everything = library.search(SearchRequest(query="single cell", scope="answer"))
    assert everything.evidence
    assert everything.config["corpus"] == "local"
    assert "notes.md" in {item["title"] for item in everything.evidence}
    assert "\x00" not in everything.evidence[0]["content"]

    scoped = library.search(SearchRequest(query="spatial", scope="answer", project_id="p2"))
    assert [item["title"] for item in scoped.evidence] == ["survey.txt"]
    assert (
        library.search(SearchRequest(query="spatial", scope="answer", project_id="p1")).evidence
        == []
    )


def test_run_memory_is_opt_in(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.save_answer(
        question="如何解释单细胞聚类", answer="按 marker 与 QC 复核。", project_id="p1"
    )
    library.add_run_summary(
        {
            "run_id": "r1",
            "analysis_type": "single_cell_clustering",
            "intent": "聚类单细胞样本",
            "status": "success",
        }
    )

    default = library.search(SearchRequest(query="单细胞", scope="answer"))
    assert default.evidence
    assert all("运行记忆" not in item["title"] for item in default.evidence)

    with_runs = library.search(
        SearchRequest(query="单细胞", scope="answer", include_run_memory=True)
    )
    assert any("运行记忆" in item["title"] for item in with_runs.evidence)


def test_run_summary_drops_paths_and_sample_ids() -> None:
    execution = SimpleNamespace(
        run_id="r1",
        intent=SimpleNamespace(
            analysis_type="single_cell", original_input="分析 D:\\data\\pbmc.csv"
        ),
        parameters=SimpleNamespace(
            model_dump=lambda: {
                "input_files": ["D:\\data\\pbmc.csv"],
                "genes": ["TP53"],
                "sample_id": "S1",
                "skill_plan": {"matrix_path": "D:\\data\\matrix.mtx", "resolution": 0.8},
            }
        ),
        steps=[
            SimpleNamespace(
                step_id="s1", tool="run_sc_qc", output=SimpleNamespace(status="success")
            )
        ],
        outputs=[SimpleNamespace(name="qc.csv", type="table")],
        meta={"context": {"session_id": "s1", "project_id": "p1"}},
    )

    summary = summarize_execution(execution)

    assert summary is not None
    assert "D:\\" not in str(summary)
    assert "input_files" not in summary["parameters"]
    assert "sample_id" not in summary["parameters"]
    assert summary["parameters"]["skill_plan"]["resolution"] == 0.8


def test_cancelled_run_does_not_write_summary() -> None:
    execution = SimpleNamespace(
        run_id="r1",
        intent=SimpleNamespace(analysis_type="single_cell", original_input="聚类"),
        parameters=SimpleNamespace(model_dump=lambda: {}),
        steps=[SimpleNamespace(step_id="s1", tool="run", output=SimpleNamespace(status="success"))],
        outputs=[],
        meta={"dynamic_script": {"status": "cancelled"}},
    )

    assert summarize_execution(execution) is None


def test_unsupported_and_clear(tmp_path: Path) -> None:
    library = _library(tmp_path)
    with pytest.raises(LibraryError):
        library.import_bytes(b"binary", "image.png")
    library.import_bytes(b"# notes\nbody", "a.md")
    assert library.stats()["documents"] == 1
    library.clear()
    assert library.stats()["documents"] == 0
    assert library.search(SearchRequest(query="notes")).evidence == []


def test_exhaustive_pagination_and_source_text(tmp_path: Path) -> None:
    library = _library(tmp_path)
    for index in range(55):
        library.import_bytes(f"shared marker topic document {index}".encode(), f"d{index}.txt")
    first = library.search(SearchRequest(query="shared", scope="exhaustive"))
    assert first.has_more
    assert first.next_cursor
    second = library.search(
        SearchRequest(query="shared", scope="exhaustive", cursor=first.next_cursor)
    )
    assert second.sources
    source = library.search(
        SearchRequest(query="shared", scope="exhaustive", source_id=second.sources[0]["source_id"])
    )
    assert source.evidence and source.evidence[0]["content"]


def test_pdf_import_extracts_text(tmp_path: Path) -> None:
    library = _library(tmp_path)
    document = library.import_bytes(_pdf_bytes("local pdf marker for retrieval"), "paper.pdf")
    assert document["status"] == "ready"
    result = library.search(SearchRequest(query="local pdf marker"))
    assert result.evidence
    assert "local pdf marker for retrieval" in result.evidence[0]["content"]


def test_library_persists_after_reopen(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(_pdf_bytes("persistent pdf marker"), "paper.pdf")
    reopened = LocalKnowledgeLibrary(tmp_path / "local.db")

    assert reopened.list_documents()[0]["title"] == "paper.pdf"
    assert reopened.search(SearchRequest(query="persistent pdf")).evidence
