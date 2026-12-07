"""本地私有知识库：SQLite + FTS5，文档与索引都不离开本机。"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import re
import sqlite3
import time
import zipfile
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import quote
from xml.etree import ElementTree

from src.config import data_root
from src.knowledge import qa

TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".csv"}
BINARY_SUFFIXES = {".pdf", ".docx"}
ALLOWED_SUFFIXES = TEXT_SUFFIXES | BINARY_SUFFIXES

MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_LIBRARY_BYTES = 2 * 1024 * 1024 * 1024
CHUNK_CHARS = 800
CHUNK_OVERLAP = 100

_CONTROL_TRANSLATION = {code: None for code in range(0x20) if code not in (0x09, 0x0A, 0x0D)}
_CONTROL_TRANSLATION[0x7F] = None
SCAN_TEXT_MIN_CHARS = 20
CURSOR_VERSION = 1

LOCAL_CORPUS = "local"
LOCAL_COVERAGE = "仅基于本地资料，不代表已找全或可作全面综述。"
EMPTY_LIBRARY = "本地资料库为空，请先在知识面板导入资料。"
MARKDOWN_SUFFIXES = {".md", ".markdown"}
_HEADER_FIELD_RE = re.compile(r"^(DOI|PMID|PMCID|URL)\s*[:：]\s*(.*)$", re.IGNORECASE)
_DOI_VALUE_RE = re.compile(r"^10\.[0-9]{4,9}/\S+$")
_PMID_VALUE_RE = re.compile(r"^[0-9]+$")
_PATH_PATTERN = re.compile(
    r'(?:[A-Za-z]:[\\/]|\\\\|(?<![\w/])/(?:home|data|tmp|Users|root)/)[^\s"\'，。；;]+'
)
_LOCAL_PATH_HINT_RE = re.compile(
    r"(?:(?i:(?<![A-Za-z0-9_])file:/)|(?<![A-Za-z0-9_])[A-Za-z]:[\\/]|\\\\[^\\\s]|"
    r"(?:^|[^\w/:])(?://[^/\s]+|/[^\s/]+)|(?<=[\u4e00-\u9fff]:)/[^\s/]+)"
)
_PRIVATE_KEYS = {
    "barcode",
    "barcodes",
    "barcode_file",
    "coordinates",
    "input_files",
    "matrix_path",
    "sample_id",
    "sample_ids",
    "spatial_coords",
}


class LibraryError(Exception):
    """可安全展示给用户的本地库错误。"""


class LocalKnowledgeLibrary:
    """本地文档、片段与 FTS5 索引的唯一读写入口。"""

    def __init__(self, db_path: Path | str, files_dir: Path | str | None = None) -> None:
        """打开或创建本地库、文件目录与 FTS5 索引。"""
        self.db_path = Path(db_path)
        self.files_dir = Path(files_dir) if files_dir is not None else self.db_path.parent / "files"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self._init()

    def _conn(self) -> sqlite3.Connection:
        """返回启用 WAL 的连接。"""
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init(self) -> None:
        """创建文档、片段与 FTS5 表。"""
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    origin TEXT NOT NULL DEFAULT '',
                    source_kind TEXT NOT NULL DEFAULT 'document',
                    project_id TEXT,
                    status TEXT NOT NULL DEFAULT 'ready',
                    error TEXT NOT NULL DEFAULT '',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    mime_type TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    indexed_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
                    ordinal INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    UNIQUE(doc_id, ordinal)
                );
                CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    content, tokenize='trigram'
                );
                """
            )
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
            if "mime_type" not in columns:
                conn.execute("ALTER TABLE documents ADD COLUMN mime_type TEXT NOT NULL DEFAULT ''")
            if "indexed_at" not in columns:
                conn.execute("ALTER TABLE documents ADD COLUMN indexed_at TEXT NOT NULL DEFAULT ''")

    def _now(self) -> str:
        """返回 UTC ISO 时间。"""
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def _total_bytes(self, conn: sqlite3.Connection) -> int:
        """汇总文档登记大小。"""
        row = conn.execute("SELECT COALESCE(SUM(size_bytes), 0) FROM documents").fetchone()
        return int(row[0] if row else 0)

    def stats(self) -> dict[str, Any]:
        """返回文档数、库占用与可恢复状态。"""
        with self._conn() as conn:
            count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            ready = conn.execute(
                "SELECT COUNT(*) FROM documents WHERE status = 'ready'"
            ).fetchone()[0]
            return {
                "documents": int(count),
                "ready": int(ready),
                "bytes": self._total_bytes(conn),
                "max_bytes": MAX_LIBRARY_BYTES,
            }

    def list_documents(self) -> list[dict[str, Any]]:
        """列出文档；不返回服务器路径或正文。"""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT doc_id, title, source_kind, project_id, status, error, size_bytes, "
                "mime_type, created_at, indexed_at, updated_at FROM documents "
                "ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        """按 id 读取文档元数据。"""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT doc_id, title, source_kind, project_id, status, error, size_bytes, "
                "origin, mime_type, created_at, indexed_at, updated_at FROM documents "
                "WHERE doc_id = ?",
                (doc_id,),
            ).fetchone()
        return dict(row) if row else None

    def import_path(self, source: Path | str, *, project_id: str | None = None) -> dict[str, Any]:
        """导入本机文件；内容 hash 相同则复用已有文档。"""
        path = Path(source)
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            raise LibraryError(f"暂不支持的文件类型：{path.suffix or '无扩展名'}")
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise LibraryError("无法读取文件") from exc
        return self.import_bytes(
            data,
            path.name,
            project_id=project_id,
            mime_type=mimetypes.guess_type(path.name)[0] or "",
        )

    def import_bytes(
        self,
        data: bytes,
        filename: str,
        *,
        project_id: str | None = None,
        mime_type: str = "",
    ) -> dict[str, Any]:
        """导入内存中的文件；先查重和限额，再落盘建索引。"""
        suffix = Path(filename).suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise LibraryError(f"暂不支持的文件类型：{suffix or '无扩展名'}")
        if not data:
            raise LibraryError("文件为空")
        if len(data) > MAX_FILE_BYTES:
            raise LibraryError("单个文件不能超过 100 MB")
        doc_id = hashlib.sha256(data).hexdigest()
        existing = self.get_document(doc_id)
        if existing is not None:
            return existing
        with self._conn() as conn:
            if self._total_bytes(conn) + len(data) > MAX_LIBRARY_BYTES:
                raise LibraryError("本地知识库总量不能超过 2 GB")
        target = self.files_dir / f"{doc_id}{suffix}"
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_bytes(data)
        temporary.replace(target)
        title = Path(filename).name
        created = self._now()
        try:
            text = self._extract_text(target)
        except Exception as exc:  # noqa: BLE001 - 解析失败要留下可重试记录
            message = str(exc) or "无法解析文档"
            with self._conn() as conn:
                conn.execute(
                    "INSERT INTO documents(doc_id,title,origin,source_kind,project_id,status,"
                    "error,size_bytes,mime_type,created_at,indexed_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        doc_id,
                        title,
                        target.name,
                        "document",
                        project_id,
                        "failed",
                        message,
                        len(data),
                        mime_type,
                        created,
                        "",
                        created,
                    ),
                )
            raise LibraryError(message) from exc
        return self._store_text(
            doc_id,
            title=title,
            text=text,
            origin=target.name,
            source_kind="document",
            project_id=project_id,
            size_bytes=len(data),
            mime_type=mime_type,
        )

    def _store_text(
        self,
        doc_id: str,
        *,
        title: str,
        text: str,
        origin: str,
        source_kind: str,
        project_id: str | None,
        size_bytes: int,
        mime_type: str = "",
    ) -> dict[str, Any]:
        """写入文档与片段；旧片段先清空，支持失败重试覆盖。"""
        created = self._now()
        clean_text = text.translate(_CONTROL_TRANSLATION)
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO documents(doc_id,title,origin,source_kind,project_id,"
                "status,error,size_bytes,mime_type,created_at,indexed_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    doc_id,
                    title,
                    origin,
                    source_kind,
                    project_id,
                    "ready",
                    "",
                    size_bytes,
                    mime_type,
                    created,
                    created,
                    created,
                ),
            )
            old = conn.execute("SELECT seq FROM chunks WHERE doc_id = ?", (doc_id,)).fetchall()
            if old:
                conn.executemany(
                    "DELETE FROM chunks_fts WHERE rowid = ?", [(row[0],) for row in old]
                )
                conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            for ordinal, content in enumerate(split_text(clean_text)):
                cursor = conn.execute(
                    "INSERT INTO chunks(doc_id, ordinal, content) VALUES(?,?,?)",
                    (doc_id, ordinal, content),
                )
                conn.execute(
                    "INSERT INTO chunks_fts(rowid, content) VALUES(?,?)",
                    (cursor.lastrowid, content),
                )
        doc = self.get_document(doc_id)
        assert doc is not None
        return doc

    def retry(self, doc_id: str) -> dict[str, Any]:
        """重新解析失败文档；成功后清除旧失败状态。"""
        doc = self.get_document(doc_id)
        if doc is None:
            raise LibraryError("文档不存在")
        suffix = Path(str(doc.get("origin") or "")).suffix.lower()
        path = self.files_dir / f"{doc_id}{suffix}"
        if not path.exists():
            raise LibraryError("原始文件已丢失，请重新导入")
        try:
            text = self._extract_text(path)
        except Exception as exc:  # noqa: BLE001 - 重试失败仍保留失败记录
            with self._conn() as conn:
                conn.execute(
                    "UPDATE documents SET status='failed', error=?, updated_at=? WHERE doc_id=?",
                    (str(exc) or "无法解析文档", self._now(), doc_id),
                )
            raise LibraryError(str(exc) or "无法解析文档") from exc
        return self._store_text(
            doc_id,
            title=str(doc["title"]),
            text=text,
            origin=str(doc.get("origin") or ""),
            source_kind=str(doc.get("source_kind") or "document"),
            project_id=doc.get("project_id"),
            size_bytes=int(doc.get("size_bytes") or 0),
            mime_type=str(doc.get("mime_type") or ""),
        )

    def delete(self, doc_id: str) -> None:
        """删除文档、片段、索引和存储文件。"""
        doc = self.get_document(doc_id)
        if doc is None:
            raise LibraryError("文档不存在")
        with self._conn() as conn:
            seqs = conn.execute("SELECT seq FROM chunks WHERE doc_id = ?", (doc_id,)).fetchall()
            conn.executemany("DELETE FROM chunks_fts WHERE rowid = ?", [(row[0],) for row in seqs])
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
            conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
        for path in self.files_dir.glob(f"{doc_id}*"):
            path.unlink(missing_ok=True)

    def clear(self) -> None:
        """清空全部本地资料；已删除内容不会在重启后复活。"""
        with self._conn() as conn:
            conn.execute("DELETE FROM chunks_fts")
            conn.execute("DELETE FROM chunks")
            conn.execute("DELETE FROM documents")
        for path in self.files_dir.glob("*"):
            if path.is_file():
                path.unlink(missing_ok=True)

    def save_answer(
        self,
        *,
        question: str,
        answer: str,
        citations: list[dict[str, Any]] | None = None,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        """把一条回答保存为可检索文档，并保留引用标题与证据编号。"""
        lines = [f"问题：{question}", "", answer, ""]
        for item in citations or []:
            lines.append(f"引用：{item.get('title', '')} [{item.get('evidence_id', '')}]")
        text = "\n".join(lines).strip()
        doc_id = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return self._store_text(
            doc_id,
            title=question[:120] or "已保存回答",
            text=text,
            origin="",
            source_kind="saved_answer",
            project_id=project_id,
            size_bytes=len(text.encode("utf-8")),
            mime_type="text/markdown",
        )

    def add_run_summary(self, summary: dict[str, Any]) -> dict[str, Any] | None:
        """写入成功运行的结构化摘要；不保存原始数据或样本标识。"""
        text = _run_summary_text(summary)
        if not text:
            return None
        doc_id = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return self._store_text(
            doc_id,
            title=f"运行记忆 {summary.get('run_id', '')}".strip(),
            text=text,
            origin="",
            source_kind="run_summary",
            project_id=summary.get("project_id"),
            size_bytes=len(text.encode("utf-8")),
            mime_type="text/markdown",
        )

    def search(
        self,
        request: Any,
        *,
        reranker: qa.Reranker | None = None,
    ) -> qa.EvidenceRetrieval:
        """三档本地检索；reranker 仅用于服务端语料，本地保持确定性排序。"""
        if reranker is not None:
            # 本地库不送正文给外部重排服务，避免私有资料离开本机。
            pass
        scope = request.scope
        if request.source_id:
            return self._source_text(request)
        hits = self._query_hits(
            request.query,
            project_id=request.project_id,
            include_run_memory=bool(getattr(request, "include_run_memory", False)),
            run_memory_only=bool(getattr(request, "run_memory_only", False)),
        )
        if not hits:
            return qa.EvidenceRetrieval(
                evidence=[],
                sources=[],
                untraceable=0,
                config={"retrieval_calls": 1, "corpus": LOCAL_CORPUS},
                no_results=True,
                coverage_message=self._empty_message(),
            )
        if scope == "exhaustive":
            return self._exhaustive(request, hits)
        documents = _group_documents(hits)
        if scope == "survey":
            limit = qa.evidence_limit(
                request.max_evidence, default=qa.SURVEY_DEFAULT_SOURCES, hard=qa.SURVEY_MAX_SOURCES
            )
            selected = _select_chunks(documents, max_docs=limit, per_doc=2)
            content_chars = qa.SURVEY_EVIDENCE_CHARS
        else:
            limit = qa.evidence_limit(
                request.max_evidence,
                default=qa.ANSWER_DEFAULT_EVIDENCE,
                hard=qa.ANSWER_MAX_EVIDENCE,
            )
            selected = _select_chunks(documents, max_docs=None, per_doc=3, max_chunks=limit)
            content_chars = 0
        headers = self._document_headers([str(row["doc_id"]) for row, _ in selected])
        evidence, sources = _build_records(selected, content_chars=content_chars, headers=headers)
        return qa.EvidenceRetrieval(
            evidence=evidence,
            sources=sources,
            untraceable=0,
            config={"retrieval_calls": 1, "corpus": LOCAL_CORPUS},
            coverage_message=LOCAL_COVERAGE,
        )

    def _exhaustive(self, request: Any, hits: list[sqlite3.Row]) -> qa.EvidenceRetrieval:
        """按来源分页返回 exhaustive 结果。"""
        documents = _group_documents(hits)
        offset = 0
        if request.cursor:
            offset = _decode_cursor(request.query, request.cursor)
        page_docs = documents[offset : offset + qa.EXHAUSTIVE_PAGE_SOURCES]
        if not page_docs:
            raise ValueError("cursor 超出当前结果范围")
        selected = []
        for document in page_docs:
            selected.append(document[0])
        headers = self._document_headers([str(row["doc_id"]) for row, _ in selected])
        evidence, sources = _build_records(
            selected, content_chars=qa.EXHAUSTIVE_EVIDENCE_CHARS, headers=headers
        )
        if request.sources_only:
            evidence = []
        has_more = offset + len(page_docs) < len(documents)
        next_cursor = _encode_cursor(request.query, offset + len(page_docs)) if has_more else ""
        note = qa.EXHAUSTIVE_LAST_PAGE_NOTE if not has_more else qa.EXHAUSTIVE_COVERAGE_NOTE
        return qa.EvidenceRetrieval(
            evidence=evidence,
            sources=sources,
            untraceable=0,
            config={"retrieval_calls": 1, "corpus": LOCAL_CORPUS},
            has_more=has_more,
            next_cursor=next_cursor,
            coverage_message=f"{LOCAL_COVERAGE}{note}",
        )

    def _source_text(self, request: Any) -> qa.EvidenceRetrieval:
        """返回指定本地文档的全文片段。"""
        source_id = str(request.source_id)
        doc_id = source_id[6:] if source_id.startswith("LOCAL ") else source_id
        doc = self.get_document(doc_id)
        if doc is None or doc["status"] != "ready":
            return qa.EvidenceRetrieval.failed(
                "本地资料不存在。",
                reason=qa.RETRIEVAL_INVALID_CURSOR,
                config={"retrieval_calls": 0, "corpus": LOCAL_CORPUS},
            )
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT seq, doc_id, ordinal, content FROM chunks WHERE doc_id=? ORDER BY ordinal",
                (doc_id,),
            ).fetchall()
        selected = [({**doc, **dict(row)}, doc) for row in rows]
        headers = self._document_headers([doc_id])
        evidence, sources = _build_records(selected, content_chars=0, headers=headers)
        return qa.EvidenceRetrieval(
            evidence=evidence,
            sources=sources,
            untraceable=0,
            config={"retrieval_calls": 1, "corpus": LOCAL_CORPUS},
        )

    def _query_hits(
        self,
        query: str,
        *,
        project_id: str | None,
        include_run_memory: bool = False,
        run_memory_only: bool = False,
    ) -> list[sqlite3.Row]:
        """先走 trigram FTS，短查询回退到 LIKE。"""
        terms = _fts_terms(query)
        params: list[Any] = []
        where = ["d.status = 'ready'"]
        if run_memory_only:
            where.append("d.source_kind = 'run_summary'")
        elif not include_run_memory:
            where.append("d.source_kind <> 'run_summary'")
        if project_id:
            where.append("d.project_id = ?")
            params.append(project_id)
        with self._conn() as conn:
            if terms:
                sql = (
                    "SELECT c.seq, c.doc_id, c.ordinal, c.content, d.title, d.project_id, "
                    "d.source_kind FROM chunks_fts f JOIN chunks c ON c.seq = f.rowid "
                    "JOIN documents d ON d.doc_id = c.doc_id WHERE "
                    + " AND ".join(where)
                    + " AND chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 2000"
                )
                params.append(terms)
                return conn.execute(sql, params).fetchall()
            if not query.strip():
                return []
            sql = (
                "SELECT c.seq, c.doc_id, c.ordinal, c.content, d.title, d.project_id, "
                "d.source_kind FROM chunks c JOIN documents d ON d.doc_id = c.doc_id WHERE "
                + " AND ".join(where)
                + " AND c.content LIKE ? ORDER BY c.doc_id, c.ordinal LIMIT 2000"
            )
            params.append(f"%{query.strip()}%")
            return conn.execute(sql, params).fetchall()

    def _empty_message(self) -> str:
        """区分空库与无命中。"""
        return EMPTY_LIBRARY if self.stats()["documents"] == 0 else "本地资料库没有找到相关内容。"

    def _document_headers(self, doc_ids: list[str]) -> dict[str, dict[str, str]]:
        """只读取已选 Markdown 文档首片的书目头，旧库无需重新导入。"""
        unique = list(dict.fromkeys(doc_ids))
        if not unique:
            return {}
        placeholders = ",".join("?" for _ in unique)
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT c.doc_id, c.content, d.origin FROM chunks c "
                "JOIN documents d ON d.doc_id = c.doc_id "
                f"WHERE c.ordinal = 0 AND c.doc_id IN ({placeholders})",
                unique,
            ).fetchall()
        headers: dict[str, dict[str, str]] = {}
        for row in rows:
            if Path(str(row["origin"] or "")).suffix.lower() not in MARKDOWN_SUFFIXES:
                continue
            parsed = parse_markdown_header(str(row["content"]))
            if parsed is not None:
                headers[str(row["doc_id"])] = parsed
        return headers

    def _extract_text(self, path: Path) -> str:
        """按扩展名提取 PDF/DOCX 或文本编码。"""
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return _extract_pdf(path)
        if suffix == ".docx":
            return _extract_docx(path)
        raw = path.read_bytes()
        for encoding in ("utf-8-sig", "gbk"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
        raise LibraryError("无法识别文本编码")


def split_text(text: str) -> list[str]:
    """按 800 字、100 字重叠切分；空白文档返回空列表。"""
    clean = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not clean:
        return []
    if len(clean) <= CHUNK_CHARS:
        return [clean]
    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(start + CHUNK_CHARS, len(clean))
        piece = clean[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(clean):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks


def _extract_pdf(path: Path) -> str:
    """用 pypdf 提取文本；扫描件没有文本时明确报错。"""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出可操作错误
        raise LibraryError("PDF 解析组件不可用，请重新安装应用") from exc
    try:
        reader = PdfReader(str(path))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:  # noqa: BLE001 - 第三方解析异常统一转为用户提示
        raise LibraryError("无法解析 PDF") from exc
    if len(text.strip()) < SCAN_TEXT_MIN_CHARS:
        raise LibraryError("未提取到文本，可能是扫描件")
    return text


def _extract_docx(path: Path) -> str:
    """直接读取 DOCX 的 word/document.xml，避免额外依赖。"""
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise LibraryError("无法解析 DOCX") from exc
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise LibraryError("无法解析 DOCX") from exc
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for paragraph in root.iter(f"{namespace}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{namespace}t"))
        if text.strip():
            paragraphs.append(text)
    return "\n".join(paragraphs)


def _fts_terms(query: str) -> str:
    """把查询拆成 trigram 可用的短语；全部短于 3 字符时返回空串走 LIKE。"""
    tokens = [token for token in re.findall(r"[\w\u4e00-\u9fff]+", query) if len(token) >= 3]
    if not tokens:
        return ""
    return " OR ".join(f'"{token.replace(chr(34), chr(34) * 2)}"' for token in tokens)


def _group_documents(hits: list[sqlite3.Row]) -> list[list[tuple[sqlite3.Row, Any]]]:
    """按首次命中顺序把片段分到文档。"""
    grouped: dict[str, list[tuple[sqlite3.Row, Any]]] = {}
    order: list[str] = []
    for row in hits:
        key = str(row["doc_id"])
        if key not in grouped:
            grouped[key] = []
            order.append(key)
        grouped[key].append((row, row))
    return [grouped[key] for key in order]


def _select_chunks(
    documents: list[list[tuple[sqlite3.Row, Any]]],
    *,
    max_docs: int | None,
    per_doc: int,
    max_chunks: int | None = None,
) -> list[tuple[sqlite3.Row, Any]]:
    """按文档与片段上限选片。"""
    selected: list[tuple[sqlite3.Row, Any]] = []
    for document in documents[:max_docs]:
        for item in document[:per_doc]:
            selected.append(item)
            if max_chunks is not None and len(selected) >= max_chunks:
                return selected
    return selected


def parse_markdown_header(content: str) -> dict[str, str] | None:
    """解析导入 Markdown 首片的 `# 题名` 与紧随其后的书目行。"""
    lines = content.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index >= len(lines):
        return None
    title_line = lines[index].rstrip()
    if not title_line.startswith("# "):
        return None
    raw_title = title_line[2:].strip()
    if not raw_title:
        return None
    title = "" if _LOCAL_PATH_HINT_RE.search(raw_title) else raw_title
    fields: dict[str, str] = {}
    index += 1
    while index < len(lines):
        raw_line = lines[index].rstrip()
        line = raw_line.strip()
        if not line:
            break
        # 四空格或 Tab 起头是 Markdown 代码块，不能当作书目声明。
        if raw_line.startswith("\t") or len(raw_line) - len(raw_line.lstrip(" ")) >= 4:
            break
        match = _HEADER_FIELD_RE.match(line)
        if match is None:
            break
        key = match.group(1).upper()
        if key not in fields:
            fields[key] = match.group(2).strip()
        index += 1
    doi = fields.get("DOI", "").strip()
    if not _DOI_VALUE_RE.match(doi):
        doi = ""
    pmid = fields.get("PMID", "").strip()
    if not _PMID_VALUE_RE.match(pmid):
        pmid = ""
    if not doi and not pmid:
        return None
    url = (
        f"https://doi.org/{quote(doi, safe='/')}"
        if doi
        else f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
    )
    return {"title": title, "doi": doi, "pmid": pmid, "url": url}


def _build_records(
    selected: list[tuple[sqlite3.Row, Any]],
    *,
    content_chars: int,
    headers: dict[str, dict[str, str]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把片段转成对话证据包与去重来源。"""
    headers = headers or {}
    evidence: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {}
    for row, _document in selected:
        doc_id = str(row["doc_id"])
        content = str(row["content"])
        header = headers.get(doc_id) or {}
        title = header.get("title") or str(row["title"])
        doi = header.get("doi", "")
        pmid = header.get("pmid", "")
        url = header.get("url", "")
        evidence_id = f"E{row['seq']}"
        source_id = f"LOCAL {doc_id}"
        entry = {
            "evidence_id": evidence_id,
            "chunk_id": f"{doc_id}:{row['ordinal']}",
            "reference_id": "",
            "content": content if content_chars <= 0 else content[:content_chars],
            "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "file_path": "",
            "source_id": source_id,
            "title": title,
            "year": "",
            "kind": "document",
            "url": url,
            "corpus": LOCAL_CORPUS,
            "locator": f"第 {int(row['ordinal']) + 1} 段",
            "truncated": content_chars > 0 and len(content) > content_chars,
        }
        evidence.append(entry)
        source = sources.get(source_id)
        if source is None:
            sources[source_id] = {
                "source_id": source_id,
                "pmid": pmid,
                "doi": doi,
                "title": title,
                "year": "",
                "species": "",
                "tissue": "",
                "technology": "",
                "url": url,
                "evidence_ids": [evidence_id],
                "corpus": LOCAL_CORPUS,
                "source_kind": str(row["source_kind"]),
                "project_id": row["project_id"] or "",
            }
        else:
            source["evidence_ids"].append(evidence_id)
    return evidence, list(sources.values())


def _query_fingerprint(query: str) -> str:
    """生成绑定查询的游标指纹。"""
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


def _encode_cursor(query: str, offset: int) -> str:
    """编码带查询指纹与偏移的游标。"""
    payload = {"v": CURSOR_VERSION, "q": _query_fingerprint(query), "offset": offset}
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(zlib.compress(raw)).decode("ascii").rstrip("=")


def _decode_cursor(query: str, raw: str) -> int:
    """校验并解码游标；损坏或换查询时抛 ValueError。"""
    try:
        padding = "=" * (-len(raw) % 4)
        payload = json.loads(zlib.decompress(base64.urlsafe_b64decode(raw + padding)))
    except Exception as exc:  # noqa: BLE001 - 损坏游标统一报无效
        raise ValueError("malformed cursor") from exc
    if (
        not isinstance(payload, dict)
        or payload.get("v") != CURSOR_VERSION
        or payload.get("q") != _query_fingerprint(query)
        or not isinstance(payload.get("offset"), int)
    ):
        raise ValueError("cursor does not match query")
    return int(payload["offset"])


def _run_summary_text(summary: dict[str, Any]) -> str:
    """把运行摘要压成可检索文本；调用方负责只传允许字段。"""
    lines: list[str] = []
    for key in (
        "run_id",
        "session_id",
        "project_id",
        "analysis_type",
        "intent",
        "parameters",
        "steps",
        "outputs",
        "status",
    ):
        value = summary.get(key)
        if value in (None, "", [], {}):
            continue
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False, sort_keys=True)
        lines.append(f"{key}: {value}")
    return "\n".join(lines)


def _safe_summary_value(value: Any, *, key: str = "") -> Any:
    """运行摘要只保留参数含义，路径、样本标识与坐标一律不落库。"""
    if key.lower() in _PRIVATE_KEYS:
        return None
    if isinstance(value, dict):
        return {
            str(child_key): safe
            for child_key, child in value.items()
            if (safe := _safe_summary_value(child, key=str(child_key))) not in (None, "", [], {})
        }
    if isinstance(value, list):
        return [
            safe
            for child in value
            if (safe := _safe_summary_value(child)) not in (None, "", [], {})
        ]
    if isinstance(value, str):
        return _PATH_PATTERN.sub("<path>", value)
    return value


def _enum_text(value: Any) -> str:
    """枚举取 value，其他值保持字符串。"""
    return str(getattr(value, "value", value))


def summarize_execution(execution: Any) -> dict[str, Any] | None:
    """只从成功的分析运行生成摘要；失败/待确认返回 None。"""
    intent = getattr(execution, "intent", None)
    analysis_type = getattr(intent, "analysis_type", None)
    if analysis_type is None or len(getattr(execution, "steps", []) or []) == 0:
        return None
    meta = getattr(execution, "meta", {}) or {}
    if (meta.get("dynamic_script") or {}).get("status") in ("cancelled", "aborted"):
        return None
    statuses = [getattr(getattr(step, "output", None), "status", None) for step in execution.steps]
    if not statuses or any(_enum_text(status) != "success" for status in statuses):
        return None
    context = meta.get("context") if isinstance(meta.get("context"), dict) else {}
    params = getattr(execution, "parameters", None)
    raw_params = params.model_dump() if hasattr(params, "model_dump") else params
    return {
        "run_id": getattr(execution, "run_id", ""),
        "session_id": context.get("session_id", ""),
        "project_id": context.get("project_id"),
        "analysis_type": _enum_text(analysis_type),
        "intent": _PATH_PATTERN.sub("<path>", str(getattr(intent, "original_input", "")))[:500],
        "parameters": _safe_summary_value(raw_params),
        "steps": [
            {
                "step_id": getattr(step, "step_id", ""),
                "tool": getattr(step, "tool", ""),
                "status": _enum_text(getattr(getattr(step, "output", None), "status", "")),
            }
            for step in execution.steps
        ],
        "outputs": [
            {
                "name": getattr(output, "name", ""),
                "type": getattr(output, "type", ""),
            }
            for output in getattr(execution, "outputs", []) or []
        ],
        "status": "success",
    }


def default_library_path() -> Path:
    """本地库默认位于项目 data 目录，可用环境变量覆盖。"""
    override = os.environ.get("CELLSPATIO_LOCAL_KB_DB", "").strip()
    if override:
        return Path(override)
    return data_root() / "knowledge" / "local_library.db"
