# -*- coding: utf-8 -*-
"""LlamaIndex adapter for omni-md-toolkit (optional dependency).

Requires ``llama-index-core`` (installed via ``pip install "omni-md-toolkit[rag]"``).
The dependency is imported lazily when data is loaded.
"""
from __future__ import annotations

from ._common import RAG_EXTRA_HINT, build_metadata, iter_chunks, normalize_chunk_options

__all__ = ["OmniMdReader"]


def _import_document():
    try:
        from llama_index.core.schema import Document
        return Document
    except ImportError:
        pass
    try:
        from llama_index.core import Document
        return Document
    except ImportError as exc:
        raise ImportError(
            "LlamaIndex 适配器需要 llama-index-core。请安装："
            f'{RAG_EXTRA_HINT}（或 pip install "llama-index-core>=0.10"）。'
        ) from exc


class OmniMdReader:
    """Read Markdown files/directories into LlamaIndex ``Document`` objects."""

    def __init__(self, path_or_dir=None, chunk=None, *, recursive=True):
        self.path_or_dir = path_or_dir
        self.chunk = normalize_chunk_options(chunk)
        self.recursive = recursive

    def lazy_load_data(self, path_or_dir=None):
        """Return an iterator of LlamaIndex ``Document`` objects."""
        document_cls = _import_document()
        target = path_or_dir if path_or_dir is not None else self.path_or_dir
        if target is None:
            raise ValueError("需要提供 path_or_dir（构造参数或 load_data 参数）")

        def _iter():
            for source_path, index, chunk_item in iter_chunks(
                target, chunk=self.chunk, recursive=self.recursive
            ):
                yield document_cls(
                    text=chunk_item.text,
                    metadata=build_metadata(source_path, index, chunk_item),
                )

        return _iter()

    def load_data(self, path_or_dir=None):
        """Return a list of LlamaIndex ``Document`` objects."""
        return list(self.lazy_load_data(path_or_dir))
