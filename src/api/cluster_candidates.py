"""单簇候选：只从本地结构化标志物条目按重合度提取，不做自由命名。

候选是探索性解释，不是细胞类型结论；文献只提供可定位依据，缺证据时明确返回未知。
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import time
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

import openpyxl

from src.api.verified_artifact import verified_rows
from src.knowledge.backend import SearchRequest, envelope_from_retrieval
from src.knowledge.curated_sources import CELLMARKER_PATH

MAX_CANDIDATES = 5
MAX_MARKERS = 8
MAX_EVIDENCE = 4
# 单行标识与效应量都要有界：预览、候选与注释共用同一份清洗规则。
MAX_TOKEN_CHARS = 64

logger = logging.getLogger(__name__)
_SPLIT = re.compile(r"[,;，、/|]")
_NEGATIVE = re.compile(r"(not expressed|absent|negative for|未表达|不表达|阴性)", re.IGNORECASE)


def _cells(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


@lru_cache(maxsize=4)
def _load_rows(path: str, mtime: float) -> tuple[tuple[str, str, str, str, str], ...]:
    """读取 CellMarker 表；按文件 mtime 缓存，避免每次请求扫 6 万行。"""
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = workbook.active.iter_rows(values_only=True)
        header = [str(cell or "").strip().lower() for cell in next(rows)]
        index = {name: position for position, name in enumerate(header)}
        need = ("cell_name", "cellontology_id", "tissue_type", "marker", "pmid")
        if any(name not in index for name in need):
            raise ValueError("CellMarker 表缺少列")
        return tuple(
            (
                _cells(row[index["cell_name"]]),
                _cells(row[index["cellontology_id"]]),
                _cells(row[index["tissue_type"]]),
                _cells(row[index["marker"]]),
                _cells(row[index["pmid"]]),
            )
            for row in rows
            if _cells(row[index["cell_name"]])
        )
    finally:
        workbook.close()


def marker_rows(path: Path | None = None) -> tuple[tuple[str, str, str, str, str], ...]:
    """返回 (细胞名, 本体 ID, 组织, 标志物原文, PMID) 行。"""
    file = path or CELLMARKER_PATH
    return _load_rows(str(file), file.stat().st_mtime)


def clean_token(value: object, limit: int = MAX_TOKEN_CHARS) -> str | None:
    """只接受去空白后非空的单行可打印标识；超长或含空白/控制字符视为无效。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > limit:
        return None
    if any(character.isspace() or not character.isprintable() for character in text):
        return None
    return text


def top_markers(attempt: dict[str, Any], cluster_id: str) -> list[dict[str, Any]]:
    """按 avg_log2FC 取该簇最强 marker，最多 MAX_MARKERS 个有界符号。"""
    picked: dict[str, dict[str, Any]] = {}
    for row in verified_rows(attempt, "markers.csv"):
        if row.get("cluster_id") != cluster_id:
            continue
        symbol = clean_token(row.get("symbol"))
        if symbol is None:
            continue
        try:
            score = float(row.get("avg_log2FC"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if not math.isfinite(score):
            continue
        if symbol not in picked or score > picked[symbol]["avg_log2FC"]:
            picked[symbol] = {"symbol": symbol, "avg_log2FC": score}
    ordered = sorted(picked.values(), key=lambda item: item["avg_log2FC"], reverse=True)
    return [
        {"symbol": item["symbol"], "avg_log2FC": item["avg_log2FC"]}
        for item in ordered[:MAX_MARKERS]
    ]


def _symbols(text: str) -> set[str]:
    return {part.strip().upper() for part in _SPLIT.split(text) if part.strip()}


def _applicability(project_tissue: str, tissues: Iterable[str]) -> str:
    wanted = project_tissue.strip().casefold()
    values = [tissue.casefold() for tissue in tissues if tissue.strip()]
    if not values:
        return "unknown"
    for value in values:
        if wanted in value or value in wanted:
            return "yes"
    return "no"


def match_candidates(
    rows: Iterable[tuple[str, str, str, str, str]],
    markers: list[str],
    tissue: str,
) -> list[dict[str, Any]]:
    """按标志物重合度聚合细胞类型；同名细胞类型的组织与文献合并。"""
    wanted = {marker.upper() for marker in markers}
    slots: dict[str, dict[str, Any]] = {}
    for cell_name, ontology, row_tissue, marker, pmid in rows:
        matched = _symbols(marker) & wanted
        if not matched:
            continue
        slot = slots.setdefault(
            cell_name,
            {
                "cell_type": cell_name,
                "ontology": set(),
                "tissues": set(),
                "matched": set(),
                "pmids": set(),
            },
        )
        for value, key in ((ontology, "ontology"), (row_tissue, "tissues"), (pmid, "pmids")):
            if value:
                slot[key].add(value)
        slot["matched"].update(matched)

    candidates = []
    for slot in slots.values():
        applicable = _applicability(tissue, slot["tissues"])
        candidates.append(
            {
                "cell_type": slot["cell_type"],
                "ontology": sorted(slot["ontology"]),
                "matched_markers": sorted(slot["matched"]),
                "tissues": sorted(slot["tissues"])[:20],
                "pmids": sorted(slot["pmids"])[:10],
                "applicable": applicable,
            }
        )
    candidates.sort(
        key=lambda item: (
            item["applicable"] != "yes",
            -len(item["matched_markers"]),
            item["cell_type"].casefold(),
        )
    )
    return candidates[:MAX_CANDIDATES]


def _relation(content: str, cell_type: str, markers: list[str]) -> str:
    """只在文本同时提到细胞类型与本次 marker 时给依据；否定措辞视为冲突。"""
    text = content.casefold()
    if cell_type.casefold() not in text:
        return "unknown"
    for marker in markers:
        hit = text.find(marker.casefold())
        if hit < 0:
            continue
        window = text[max(0, hit - 120) : hit + 120]
        return "conflict" if _NEGATIVE.search(window) else "support"
    return "unknown"


def _search(
    backend: Any, markers: list[str], tissue: str, cell_type: str = ""
) -> tuple[list[dict], str | None]:
    """一次检索整簇 marker；检索失败只降级为依据缺失，不阻断候选。"""
    if backend is None:
        return [], "文献检索未启用；候选只有本地标志物条目"
    query = f"{cell_type} {' '.join(markers)} {tissue}".strip()
    request = SearchRequest(
        query=query, scope="answer", max_evidence=MAX_EVIDENCE, deadline=time.monotonic() + 30
    )
    try:
        envelope = envelope_from_retrieval(request, backend.search(request))
    except Exception as exc:  # 检索失败不能阻断只读浏览，但要说明依据缺失
        logger.warning("cluster candidate search failed: %s", type(exc).__name__)
        return [], f"文献检索失败（{type(exc).__name__}）；候选只有本地标志物条目"
    items = []
    for item in envelope.get("evidence") or []:
        key = item.get("content_sha256") or f"{item.get('source_id')}:{item.get('evidence_id')}"
        if not key:
            continue
        items.append(
            {
                "evidence_id": item.get("evidence_id"),
                "title": item.get("title"),
                "year": item.get("year"),
                "url": item.get("url"),
                "source_id": item.get("source_id"),
                "evidence_key": key,
                "content": str(item.get("content") or ""),
            }
        )
    return items, None


def _version(candidates: list[dict[str, Any]]) -> str:
    """候选证据版本只覆盖本地条目事实，文献是否可检索不影响记录绑定。"""
    stable = [
        {
            "cell_type": candidate["cell_type"],
            "markers": candidate["matched_markers"],
            "applicable": candidate["applicable"],
            "tissues": candidate["tissues"],
            "pmids": candidate["pmids"],
        }
        for candidate in candidates
    ]
    return hashlib.sha256(repr(stable).encode()).hexdigest()


def candidate_version(
    rows: Iterable[tuple[str, str, str, str, str]], markers: list[str], tissue: str
) -> str:
    """只按本地条目重算版本，供保存与历史核对。"""
    return _version(match_candidates(rows, markers, tissue))


def candidate_bundle(
    rows: Iterable[tuple[str, str, str, str, str]],
    markers: list[str],
    tissue: str,
    backend: Any,
) -> dict[str, Any]:
    """返回候选、依据说明与可绑定到记录的稳定证据版本。"""
    candidates = match_candidates(rows, markers, tissue)
    found, note = _search(
        backend, markers, tissue, candidates[0]["cell_type"] if candidates else ""
    )
    for candidate in candidates:
        candidate["evidence"] = [
            {
                **{key: value for key, value in item.items() if key != "content"},
                "relation": _relation(
                    item["content"], candidate["cell_type"], candidate["matched_markers"]
                ),
            }
            for item in found
        ]
    notes = []
    if note:
        notes.append(note)
    shared = sorted(
        {
            marker
            for marker in markers
            if sum(marker.upper() in candidate["matched_markers"] for candidate in candidates) > 1
        }
    )
    if shared:
        notes.append(f"多个候选共用 marker：{'、'.join(shared)}；不能仅凭这些 marker 区分")
    return {
        "candidates": candidates,
        "notes": notes,
        "evidence_version": _version(candidates),
        "unknown": not candidates,
    }


def payload(
    run: dict[str, Any],
    attempt: dict[str, Any],
    marker: dict[str, Any],
    cluster_id: str,
    *,
    blocked: list[str],
    review: dict[str, Any] | None,
    markers: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    notes: list[str],
    evidence_version: str,
    unknown: bool,
) -> dict[str, Any]:
    """单簇候选的线上形状；单独成函数以便契约测试静态校验。"""
    return {
        "run_id": run["run_id"],
        "revision": run["revision"],
        "attempt_id": attempt["attempt_id"],
        "marker_attempt_id": marker["attempt_id"],
        "cluster_id": cluster_id,
        "status": attempt["status"],
        "blocked": blocked,
        "review": review,
        "markers": markers,
        "candidates": candidates,
        "notes": notes,
        "evidence_version": evidence_version,
        "unknown": unknown,
    }
