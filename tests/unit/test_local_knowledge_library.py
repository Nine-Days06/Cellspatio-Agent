"""本地知识库：导入、检索、项目过滤、运行记忆隔离与清空。"""

from __future__ import annotations

import json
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


FORMAL_TITLE = "A Formal Paper Title."
FORMAL_DOI = "10.1000/xyz#frag"
FORMAL_PMID = "33531494"
FORMAL_URL = "https://doi.org/10.1000/xyz%23frag"
LATE_MARKER = "late_unique_marker"


def _paper_markdown() -> bytes:
    body = "filler paragraph about pseudobulk methods. " * 40
    return (
        f"# {FORMAL_TITLE}\n"
        f"DOI: {FORMAL_DOI}\n"
        f"PMID: {FORMAL_PMID}\n"
        "PMCID: PMC7854630\n"
        "URL: javascript:alert('not-an-identity')\n"
        "\n## Abstract\n"
        f"{body}\n{LATE_MARKER} appears only late in the body.\n"
    ).encode()


def test_markdown_header_identity_applies_to_late_chunk_hits(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(_paper_markdown(), "10.1038_s41467-021-21038-1.md")

    result = library.search(SearchRequest(query=LATE_MARKER, scope="answer"))

    assert result.evidence
    assert result.evidence[0]["locator"] != "第 1 段"
    assert result.evidence[0]["title"] == FORMAL_TITLE
    assert result.evidence[0]["url"] == FORMAL_URL
    source = result.sources[0]
    assert source["source_id"].startswith("LOCAL ")
    assert source["title"] == FORMAL_TITLE
    assert source["doi"] == FORMAL_DOI
    assert source["pmid"] == FORMAL_PMID
    assert source["url"] == FORMAL_URL


def test_markdown_header_identity_requires_leading_bibliographic_lines(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(b"# Notes\n\nBody mentions DOI: 10.1000/body.\n", "notes.md")
    library.import_bytes(b"# Discussion\n\n## References\n1. DOI: 10.1000/ref\n", "refs.md")
    library.import_bytes(b"DOI: 10.1000/no-title\n", "no-title.md")
    library.import_bytes(b"# Plain text\nDOI: 10.1000/txt\n", "plain.txt")

    notes = library.search(SearchRequest(query="mentions", scope="answer"))
    refs = library.search(SearchRequest(query="References", scope="answer"))
    no_title = library.search(SearchRequest(query="no-title", scope="answer"))
    plain = library.search(SearchRequest(query="Plain", scope="answer"))

    assert notes.evidence[0]["title"] == "notes.md"
    assert refs.evidence[0]["title"] == "refs.md"
    assert no_title.evidence[0]["title"] == "no-title.md"
    assert plain.evidence[0]["title"] == "plain.txt"
    assert all(source["doi"] == "" for source in notes.sources + refs.sources + no_title.sources)


def test_markdown_header_identity_consistent_across_scopes_and_reopen(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(_paper_markdown(), "imported-name.md")

    source_id = ""
    for scope in ("answer", "survey", "exhaustive"):
        result = library.search(SearchRequest(query=LATE_MARKER, scope=scope))
        assert result.sources[0]["title"] == FORMAL_TITLE
        assert result.sources[0]["doi"] == FORMAL_DOI
        assert result.sources[0]["url"] == FORMAL_URL
        source_id = result.sources[0]["source_id"]

    source_text = library.search(
        SearchRequest(query=LATE_MARKER, scope="exhaustive", source_id=source_id)
    )
    assert source_text.sources[0]["title"] == FORMAL_TITLE

    reopened = LocalKnowledgeLibrary(tmp_path / "local.db")
    reopened_result = reopened.search(SearchRequest(query=LATE_MARKER, scope="answer"))
    assert reopened_result.sources[0]["title"] == FORMAL_TITLE
    assert reopened_result.sources[0]["doi"] == FORMAL_DOI


def test_header_identity_reaches_actual_tool_payload(tmp_path: Path) -> None:
    from src.control.agent_runtime import AgentRuntime
    from src.knowledge.backend import envelope_from_retrieval

    library = _library(tmp_path)
    library.import_bytes(_paper_markdown(), "imported-name.md")
    request = SearchRequest(query=LATE_MARKER, scope="answer")

    result = envelope_from_retrieval(request, library.search(request))
    payload = json.loads(AgentRuntime._tool_payload(result, 200_000))

    assert payload["evidence"][0]["title"] == FORMAL_TITLE
    source = payload["sources"][0]
    assert source["title"] == FORMAL_TITLE
    assert source["doi"] == FORMAL_DOI
    assert source["pmid"] == FORMAL_PMID
    assert source["url"] == FORMAL_URL


def test_markdown_header_url_uses_only_validated_identifiers(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(
        b"# PMID only\nPMID: 00123456\nURL: https://evil.example/x\n\nbody pmidonlytoken\n",
        "pmid.md",
    )
    library.import_bytes(
        b"# Bad DOI\nDOI: not-a-doi\nPMID: 7654321\n\nbody baddoitoken\n",
        "bad-doi.md",
    )

    pmid_only = library.search(SearchRequest(query="pmidonlytoken", scope="answer"))
    bad_doi = library.search(SearchRequest(query="baddoitoken", scope="answer"))

    assert pmid_only.sources[0]["doi"] == ""
    assert pmid_only.sources[0]["pmid"] == "00123456"
    assert pmid_only.sources[0]["url"] == "https://pubmed.ncbi.nlm.nih.gov/00123456/"
    assert bad_doi.sources[0]["doi"] == ""
    assert bad_doi.sources[0]["pmid"] == "7654321"
    assert bad_doi.sources[0]["url"] == "https://pubmed.ncbi.nlm.nih.gov/7654321/"


def test_markdown_header_rejects_indented_code_block_fields(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(
        b"# Notes\n\tDOI: 10.1000/tab\n\tPMID: 1234567\n\nbody tabcode\n",
        "tab-code.md",
    )
    library.import_bytes(
        b"# Notes\n    DOI: 10.1000/spaces\n    PMID: 7654321\n\nbody spacecode\n",
        "space-code.md",
    )
    library.import_bytes(
        b"# Paper\n   DOI: 10.1000/three\n\nbody threespace\n",
        "three-space.md",
    )

    tab_code = library.search(SearchRequest(query="tabcode", scope="answer"))
    space_code = library.search(SearchRequest(query="spacecode", scope="answer"))
    three_space = library.search(SearchRequest(query="threespace", scope="answer"))

    assert tab_code.evidence[0]["title"] == "tab-code.md"
    assert tab_code.sources[0]["doi"] == ""
    assert space_code.evidence[0]["title"] == "space-code.md"
    assert space_code.sources[0]["doi"] == ""
    assert three_space.evidence[0]["title"] == "Paper"
    assert three_space.sources[0]["doi"] == "10.1000/three"


@pytest.mark.parametrize(
    "title_line",
    [
        r"# C:\Users\Jane Doe\paper",
        r"# C:/Users/Jane Doe/paper",
        r"# \\server\share\Jane Doe\paper",
        r"# //server/share/Jane Doe/paper",
        r"# /home/jane/paper",
        r"# /mnt/data/paper",
        r"# /var/lib/paper",
        r"# Report <file:///mnt/example directory/result.json>",
        r"# [Report](file:///mnt/example%20directory/result.json)",
        r"# file:///var/lib/report.json",
        r"# 结果C:\Users\Example\report",
        r"# 路径:/mnt/demo/report",
        r"# 附件 file:/tmp/demo",
    ],
)
def test_markdown_header_title_falls_back_for_local_paths(tmp_path: Path, title_line: str) -> None:
    library = _library(tmp_path)
    library.import_bytes(
        (title_line + "\nDOI: 10.1000/path-header\n\nbody pathheader\n").encode(),
        "path-header.md",
    )

    result = library.search(SearchRequest(query="pathheader", scope="answer"))

    assert result.evidence[0]["title"] == "path-header.md"
    assert result.sources[0]["title"] == "path-header.md"
    assert result.sources[0]["doi"] == "10.1000/path-header"
    assert result.sources[0]["url"] == "https://doi.org/10.1000/path-header"


def test_markdown_header_title_keeps_slash_words(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(
        b"# Regulation of RNA/DNA hybrids\nDOI: 10.1000/slash-words\n\nbody slashwords\n",
        "slash-words.md",
    )
    library.import_bytes(
        b"# Data at https://example.org/a\nDOI: 10.1000/url-title\n\nbody urltitle\n",
        "url-title.md",
    )
    library.import_bytes(
        b"# A/B testing of RNA/DNA\nDOI: 10.1000/ab-title\n\nbody abtitle\n",
        "ab-title.md",
    )

    result = library.search(SearchRequest(query="slashwords", scope="answer"))
    url_title = library.search(SearchRequest(query="urltitle", scope="answer"))
    ab_title = library.search(SearchRequest(query="abtitle", scope="answer"))

    assert result.evidence[0]["title"] == "Regulation of RNA/DNA hybrids"
    assert result.sources[0]["doi"] == "10.1000/slash-words"
    assert url_title.evidence[0]["title"] == "Data at https://example.org/a"
    assert url_title.sources[0]["doi"] == "10.1000/url-title"
    assert ab_title.evidence[0]["title"] == "A/B testing of RNA/DNA"
    assert ab_title.sources[0]["doi"] == "10.1000/ab-title"


def test_markdown_header_rejects_non_ascii_digits(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(
        "# NonASCII DOI\nDOI: 10.١٢٣٤/abc\n\nbody nonasciidoi\n".encode(),
        "nonascii-doi.md",
    )
    library.import_bytes(
        "# NonASCII PMID\nPMID: ١٢٣٤٥٦\n\nbody nonasciipmid\n".encode(),
        "nonascii-pmid.md",
    )

    non_ascii_doi = library.search(SearchRequest(query="nonasciidoi", scope="answer"))
    non_ascii_pmid = library.search(SearchRequest(query="nonasciipmid", scope="answer"))

    assert non_ascii_doi.evidence[0]["title"] == "nonascii-doi.md"
    assert non_ascii_doi.sources[0]["doi"] == ""
    assert non_ascii_doi.sources[0]["url"] == ""
    assert non_ascii_pmid.evidence[0]["title"] == "nonascii-pmid.md"
    assert non_ascii_pmid.sources[0]["pmid"] == ""
    assert non_ascii_pmid.sources[0]["url"] == ""


def test_markdown_header_url_escapes_doi_suffix_punctuation(tmp_path: Path) -> None:
    library = _library(tmp_path)
    library.import_bytes(
        b"# Punctuated DOI\nDOI: 10.1000/a(b)c;d\n\nbody doipunct\n",
        "doi-punct.md",
    )

    result = library.search(SearchRequest(query="doipunct", scope="answer"))

    assert result.sources[0]["doi"] == "10.1000/a(b)c;d"
    assert result.sources[0]["url"] == "https://doi.org/10.1000/a%28b%29c%3Bd"
