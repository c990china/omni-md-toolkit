# -*- coding: utf-8 -*-
"""LangChain adapter for omni-md-toolkit (optional dependency).

Requires ``langchain-core`` (installed via ``pip install "omni-md-toolkit[rag]"``).
The dependency is imported lazily when documents are loaded, so importing this
module never requires LangChain itself.
"""
from __future__ import annotations

from ._common import RAG_EXTRA_HINT, build_metadata, iter_chunks, normalize_chunk_options

__all__ = ["OmniMdLoader"]


def _import_document():
    try:
        from langchain_core.documents import Document
    except ImportError as exc:
        raise ImportError(
            "LangChain 适配器需要 langchain-core。请安装："
            f'{RAG_EXTRA_HINT}（或 pip install "langchain-core>=0.2"）。'
        ) from exc
    return Document


class OmniMdLoader:
    """Load Markdown files/directories into LangChain ``Document`` objects."""

    def __init__(self, path_or_dir, chunk=None, *, recursive=True):
        if path_or_dir is None or str(path_or_dir).strip() == "":
            raise ValueError("path_or_dir 不能为空")
        self.path_or_dir = path_or_dir
        self.chunk = normalize_chunk_options(chunk)
        self.recursive = recursive

    def lazy_load(self):
        """Return an iterator of LangChain ``Document`` objects."""
        document_cls = _import_document()

        def _iter():
            for source_path, index, chunk_item in iter_chunks(
                self.path_or_dir, chunk=self.chunk, recursive=self.recursive
            ):
                yield document_cls(
                    page_content=chunk_item.text,
                    metadata=build_metadata(source_path, index, chunk_item),
                )

        return _iter()

    def load(self):
        """Return a list of LangChain ``Document`` objects."""
        return list(self.lazy_load())
