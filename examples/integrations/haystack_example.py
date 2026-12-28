#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Minimal real Haystack adapter example.

Uses the optional ``omni_md_toolkit.integrations.haystack.OmniMdConverter``
adapter to produce ``content`` / ``meta`` dicts and feeds them into the real
``haystack.Document`` constructor. If ``haystack-ai`` is not installed, prints
an install hint and exits with 0.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_REPO_SRC = Path(__file__).resolve().parents[2] / "src"
if _REPO_SRC.is_dir() and str(_REPO_SRC) not in sys.path:
    sys.path.insert(0, str(_REPO_SRC))

SAMPLE_MD = "# Demo\n\n## Section\n\nHello from omni-md-toolkit.\n"


def _configure_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def main() -> int:
    _configure_streams()
    try:
        from omni_md_toolkit.integrations.haystack import OmniMdConverter
    except ImportError as exc:
        print(f"跳过示例：{exc}")
        return 0

    with tempfile.TemporaryDirectory(prefix="omdt_haystack_example_") as tmp:
        sample = Path(tmp) / "sample.md"
        sample.write_text(SAMPLE_MD, encoding="utf-8")
        try:
            documents = OmniMdConverter(sample, chunk={"max_chars": 1200}).to_documents()
        except ImportError as exc:
            print("Haystack 未安装，跳过示例。安装：pip install \"omni-md-toolkit[rag]\"")
            print(f"详细信息：{exc}")
            return 0

    print(f"Loaded {len(documents)} Haystack Document(s):")
    for doc in documents:
        print(
            f"- meta={doc.meta} "
            f"chars={doc.meta['char_start']}..{doc.meta['char_end']} "
            f"tokens={doc.meta['token_count']}"
        )
        print(f"  content={doc.content!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
