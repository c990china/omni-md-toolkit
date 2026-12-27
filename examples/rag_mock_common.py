# -*- coding: utf-8 -*-
"""Shared helpers for the MOCK RAG integration examples.

IMPORTANT: This module powers examples that only *mimic* third-party framework
data shapes. Nothing here imports or validates against LangChain, LlamaIndex, or
Haystack; every produced record is explicitly marked ``mock: true`` with a
``mock_note`` stating that no real framework was used.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

MOCK_QUALIFIER = "mock / 未接真实框架"
REQUIRED_CHUNK_KEYS = ("text", "heading_path", "source", "chunk_index", "char_count")

_ASCII_TERM_RE = re.compile(r"[a-z0-9]{2,}")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


def mock_note(framework: str) -> str:
    """Return the explicit mock disclaimer embedded in docs and JSONL records."""
    return (
        f"{MOCK_QUALIFIER}：未接入真实 {framework}，仅演示数据结构映射，"
        "未做真实框架验证；输出由本地 mock 代码生成。"
    )


def configure_streams() -> None:
    """Use UTF-8 on stdout/stderr without replacing the stream wrappers."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def load_chunks(path: Path) -> list[dict]:
    """Load and validate a ``chunks.jsonl`` produced by ``rag_ingest.py``.

    Raises ``ValueError`` with file/line context when a non-empty line is not a
    JSON object, misses a required field, has a wrong field type, or carries an
    inconsistent ``char_count``.
    """
    path = Path(path)
    chunks: list[dict] = []
    text = path.read_text(encoding="utf-8")
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno}: invalid JSON: {exc.msg}") from exc
        if not isinstance(raw, dict):
            raise ValueError(f"{path}:{lineno}: expected JSON object")

        missing = [key for key in REQUIRED_CHUNK_KEYS if key not in raw]
        if missing:
            raise ValueError(
                f"{path}:{lineno}: missing required field(s): {', '.join(missing)}"
            )

        chunk_text = raw["text"]
        heading_path = raw["heading_path"]
        source = raw["source"]
        chunk_index = raw["chunk_index"]
        char_count = raw["char_count"]

        if not isinstance(chunk_text, str):
            raise ValueError(f"{path}:{lineno}: 'text' must be a string")
        if not isinstance(heading_path, list) or not all(
            isinstance(part, str) for part in heading_path
        ):
            raise ValueError(f"{path}:{lineno}: 'heading_path' must be a list of strings")
        if not isinstance(source, str):
            raise ValueError(f"{path}:{lineno}: 'source' must be a string")
        if not isinstance(chunk_index, int) or isinstance(chunk_index, bool):
            raise ValueError(f"{path}:{lineno}: 'chunk_index' must be an integer")
        if not isinstance(char_count, int) or isinstance(char_count, bool):
            raise ValueError(f"{path}:{lineno}: 'char_count' must be an integer")
        if char_count != len(chunk_text):
            raise ValueError(
                f"{path}:{lineno}: 'char_count' ({char_count}) != len(text) ({len(chunk_text)})"
            )
        chunks.append(raw)
    return chunks


def write_jsonl(records: list[dict], path: Path) -> None:
    """Write one JSON object per line (UTF-8, LF newlines)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def chunk_metadata(chunk: dict, framework: str) -> dict:
    """Build mock framework metadata from a validated chunk record."""
    return {
        "source": chunk["source"],
        "heading_path": list(chunk["heading_path"]),
        "chunk_index": chunk["chunk_index"],
        "char_count": chunk["char_count"],
        "framework": framework,
        "mock": True,
    }


def query_terms(query: str) -> list[str]:
    """Split a query into lowercase ASCII words and CJK characters (offline only)."""
    lowered = query.lower()
    terms = _ASCII_TERM_RE.findall(lowered)
    terms.extend(_CJK_CHAR_RE.findall(lowered))
    seen: set[str] = set()
    ordered: list[str] = []
    for term in terms:
        if term not in seen:
            seen.add(term)
            ordered.append(term)
    return ordered


def rank_indices(texts: list[str], query: str, top_k: int = 3) -> list[int]:
    """Rank texts by offline keyword-overlap score (NOT a real framework retriever).

    Deterministic order: descending score, then ascending original index. Empty
    or term-less queries return an empty list; non-positive ``top_k`` raises.
    """
    if top_k <= 0:
        raise ValueError("top_k must be a positive integer")
    terms = query_terms(query)
    if not terms:
        return []
    scored: list[tuple[int, int]] = []
    for idx, text in enumerate(texts):
        lowered = text.lower()
        score = sum(lowered.count(term) for term in terms)
        if score > 0:
            scored.append((score, idx))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [idx for _, idx in scored[:top_k]]
