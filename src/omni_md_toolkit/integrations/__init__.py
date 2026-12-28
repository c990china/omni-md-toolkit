# -*- coding: utf-8 -*-
"""Optional RAG framework adapters (LangChain / LlamaIndex / Haystack).

Entry points are resolved lazily via :pep:`562` module ``__getattr__`` so that
importing this package never imports any third-party RAG framework. The core
``omni_md_toolkit`` package stays dependency-free; install the optional extra
with ``pip install "omni-md-toolkit[rag]"`` when you need a real adapter.

Usage::

    from omni_md_toolkit.integrations import OmniMdLoader, OmniMdReader, OmniMdConverter
"""
from __future__ import annotations

__all__ = ["OmniMdLoader", "OmniMdReader", "OmniMdConverter"]

_EXPORTS = {
    "OmniMdLoader": (".langchain", "OmniMdLoader"),
    "OmniMdReader": (".llama_index", "OmniMdReader"),
    "OmniMdConverter": (".haystack", "OmniMdConverter"),
}


def __getattr__(name):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr = _EXPORTS[name]
    from importlib import import_module

    module = import_module(module_name, __name__)
    value = getattr(module, attr)
    globals()[name] = value
    return value
