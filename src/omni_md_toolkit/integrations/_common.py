# -*- coding: utf-8 -*-
"""Shared helpers for the optional RAG framework adapters.

This module only depends on the Python standard library and
``omni_md_toolkit.chunking`` (pure standard library as well). Framework imports
are deliberately kept inside the individual adapters so importing the package
never pulls in a third-party RAG dependency.
"""
from __future__ import annotations

from pathlib import Path

from omni_md_toolkit.chunking import Chunk, chunk_markdown

RAG_EXTRA_HINT = 'pip install "omni-md-toolkit[rag]"'
SUPPORTED_SUFFIXES = (".md", ".markdown")


def normalize_chunk_options(chunk):
    """Normalize the ``chunk`` argument into keyword arguments for ``chunk_markdown``.

    Accepted forms:

    * ``None`` -> default chunking (``strategy="heading"``, ``max_chars=2000`` ...).
    * ``int`` -> shorthand for ``{"max_chars": chunk}``.
    * ``str`` -> shorthand for ``{"strategy": chunk}``.
    * ``dict`` -> passed through as keyword arguments to ``chunk_markdown``.
    """
    if chunk is None:
        return {}
    if isinstance(chunk, bool):
        raise TypeError("chunk 不能是布尔值；请传 None、int、策略名或 dict")
    if isinstance(chunk, int):
        if chunk <= 0:
            raise ValueError("chunk 的 max_chars 必须为正整数")
        return {"max_chars": chunk}
    if isinstance(chunk, str):
        return {"strategy": chunk}
    if isinstance(chunk, dict):
        return dict(chunk)
    raise TypeError("chunk 必须是 None、int（max_chars）、str（策略名）或 dict")


def iter_source_files(path_or_dir, recursive=True):
    """Return the Markdown files for a file or directory input, deterministically sorted."""
    if path_or_dir is None or str(path_or_dir).strip() == "":
        raise ValueError("path_or_dir 不能为空")
    path = Path(path_or_dir)
    if not path.exists():
        raise FileNotFoundError(f"输入路径不存在：{path}")
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise ValueError(f"输入路径既不是文件也不是目录：{path}")
    candidates = path.rglob("*") if recursive else path.iterdir()
    files = [
        item for item in candidates
        if item.is_file() and item.suffix.lower() in SUPPORTED_SUFFIXES
    ]
    files.sort(key=lambda item: item.as_posix())
    return files


def iter_chunks(path_or_dir, chunk=None, recursive=True):
    """Yield ``(source_path, chunk_index, Chunk)`` for every Markdown chunk found."""
    options = normalize_chunk_options(chunk)
    for source_path in iter_source_files(path_or_dir, recursive=recursive):
        text = source_path.read_text(encoding="utf-8")
        chunks = chunk_markdown(text, **options)
        for index, chunk_item in enumerate(chunks):
            yield source_path, index, chunk_item


def build_metadata(source, chunk_index, chunk_item: Chunk):
    """Build the common metadata dict shared by all adapters."""
    return {
        "source": str(source),
        "heading_path": list(chunk_item.heading_path),
        "chunk_index": chunk_index,
        "char_start": chunk_item.char_start,
        "char_end": chunk_item.char_end,
        "token_count": chunk_item.token_count,
    }
