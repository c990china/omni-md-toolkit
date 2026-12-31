# -*- coding: utf-8 -*-
"""Haystack adapter for omni-md-toolkit (optional dependency).

Requires ``haystack-ai`` (installed via ``pip install "omni-md-toolkit[rag]"``).
The dependency is imported lazily when conversion runs.
"""
from __future__ import annotations

from ._common import RAG_EXTRA_HINT, build_metadata, iter_chunks, normalize_chunk_options

__all__ = ["OmniMdConverter"]


def _import_document():
    try:
        from haystack import Document
    except ImportError as exc:
        raise ImportError(
            "Haystack 适配器需要 haystack-ai。请安装："
            f'{RAG_EXTRA_HINT}（或 pip install "haystack-ai>=2.0"）。'
        ) from exc
    return Document


class OmniMdConverter:
    """Convert Markdown files/directories into Haystack-compatible dicts."""

    def __init__(self, path_or_dir=None, chunk=None, *, recursive=True):
        self.path_or_dir = path_or_dir
        self.chunk = normalize_chunk_options(chunk)
        self.recursive = recursive

    def convert(self, path_or_dir=None):
        """Return ``[{"content": ..., "meta": ...}, ...]`` dicts."""
        _import_document()
        target = path_or_dir if path_or_dir is not None else self.path_or_dir
        if target is None:
            raise ValueError("需要提供 path_or_dir（构造参数或 convert 参数）")
        results = []
        for source_path, index, chunk_item in iter_chunks(
            target, chunk=self.chunk, recursive=self.recursive
        ):
            results.append({
                "content": chunk_item.text,
                "meta": build_metadata(source_path, index, chunk_item),
            })
        return results

    def run(self, path_or_dir=None):
        """Alias for :meth:`convert`."""
        return self.convert(path_or_dir)

    def to_documents(self, path_or_dir=None):
        """Return real ``haystack.Document`` instances created from :meth:`convert`."""
        document_cls = _import_document()
        return [
            document_cls(content=item["content"], meta=item["meta"])
            for item in self.convert(path_or_dir)
        ]
