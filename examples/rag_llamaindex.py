#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LlamaIndex RAG integration example (**MOCK / 未接真实 LlamaIndex 框架**).

IMPORTANT / 重要声明:
    This example does **NOT** import, install, or call the real LlamaIndex
    framework. It only converts documents with ``rag_ingest.py`` and maps the
    resulting ``chunks.jsonl`` rows into plain dataclasses that mimic the shape
    of ``llama_index.core.schema.TextNode`` (``text`` + ``metadata`` + stable
    ``node_id``). Nothing here has been validated against a real LlamaIndex
    installation. Every output record carries ``mock: true`` and an explicit
    mock note. The optional ``--query`` demo uses simple keyword overlap, NOT a
    real LlamaIndex retriever or vector index.

Dependencies: Python standard library + ``omni-md-toolkit`` (no LlamaIndex, no
network access, no paid services).

Usage:
    # Offline synthetic demo (no external files required)
    python examples/rag_llamaindex.py --demo -o ./rag_llamaindex_out

    # Convert your own folder and emit chunks.jsonl + mock LlamaIndex nodes
    python examples/rag_llamaindex.py ./docs -o ./rag_out --recursive --max-chars 800

    # Also run the offline keyword-overlap mock retrieval demo
    python examples/rag_llamaindex.py --demo -o ./rag_llamaindex_out --query "heading"
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


def _load_sibling(name: str):
    """Load a sibling example module by path (works even when script dir is off sys.path)."""
    cache_key = f"_omdt_example_{name}"
    if cache_key in sys.modules:
        return sys.modules[cache_key]
    path = Path(__file__).resolve().with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(cache_key, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[cache_key] = mod
    spec.loader.exec_module(mod)
    return mod


_rag_ingest = _load_sibling("rag_ingest")
_rag_common = _load_sibling("rag_mock_common")

DEFAULT_MAX_CHARS = _rag_ingest.DEFAULT_MAX_CHARS
_create_demo_inputs = _rag_ingest._create_demo_inputs
chunk_markdown = _rag_ingest.chunk_markdown
ingest_folder = _rag_ingest.ingest_folder
chunk_metadata = _rag_common.chunk_metadata
configure_streams = _rag_common.configure_streams
load_chunks = _rag_common.load_chunks
mock_note = _rag_common.mock_note
rank_indices = _rag_common.rank_indices
write_jsonl = _rag_common.write_jsonl

FRAMEWORK = "llamaindex"
FRAMEWORK_LABEL = "LlamaIndex"
MOCK_NOTE = mock_note(FRAMEWORK_LABEL)
OUTPUT_FILENAME = "llamaindex_nodes.jsonl"


@dataclass(frozen=True)
class MockLlamaIndexNode:
    """Mock of ``llama_index.core.schema.TextNode`` — not a real LlamaIndex node."""

    text: str
    metadata: dict
    node_id: str

    def to_record(self) -> dict:
        return {
            "framework": FRAMEWORK,
            "mock": True,
            "mock_note": MOCK_NOTE,
            "node_id": self.node_id,
            "text": self.text,
            "metadata": dict(self.metadata),
        }


def make_node_id(source: str, chunk_index: int) -> str:
    """Deterministic mock node id derived from source path and chunk index."""
    return f"llamaindex::{source}::chunk-{chunk_index}"


def chunks_to_nodes(chunks: list[dict]) -> list[MockLlamaIndexNode]:
    """Map chunk records to mock LlamaIndex TextNodes (offline data-shape demo)."""
    return [
        MockLlamaIndexNode(
            text=chunk["text"],
            metadata=chunk_metadata(chunk, FRAMEWORK),
            node_id=make_node_id(chunk["source"], chunk["chunk_index"]),
        )
        for chunk in chunks
    ]


def chunk_markdown_to_nodes(
    md_text: str,
    source: str,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> list[MockLlamaIndexNode]:
    """Chunk Markdown via ``rag_ingest.chunk_markdown`` and wrap as mock TextNodes."""
    chunks = chunk_markdown(md_text, source=source, max_chars=max_chars)
    return chunks_to_nodes(chunks)


chunks_to_documents = chunks_to_nodes
chunk_markdown_to_documents = chunk_markdown_to_nodes


def mock_retrieve(
    nodes: list[MockLlamaIndexNode],
    query: str,
    top_k: int = 3,
) -> list[MockLlamaIndexNode]:
    """Keyword-overlap mock retrieval (NOT a real LlamaIndex retriever/index)."""
    indices = rank_indices([node.text for node in nodes], query, top_k)
    return [nodes[index] for index in indices]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=(
            "[MOCK / 未接真实 LlamaIndex] Convert a folder to Markdown + chunks.jsonl "
            "and map chunks to LlamaIndex-style TextNodes. Not connected to the real "
            "LlamaIndex framework."
        ),
    )
    ap.add_argument(
        "input_dir",
        nargs="?",
        help="Input directory containing documents to convert (omit when using --demo).",
    )
    ap.add_argument(
        "-o", "--out",
        default=None,
        help=(
            "Output directory for Markdown, manifest.jsonl, chunks.jsonl and "
            f"{OUTPUT_FILENAME} (default: <input_dir>/rag_llamaindex_md or temp dir in --demo)."
        ),
    )
    ap.add_argument(
        "-r", "--recursive",
        action="store_true",
        help="Recursively scan subdirectories.",
    )
    ap.add_argument(
        "--no-gate",
        action="store_true",
        help="Pass --no-gate to convert.py (useful for CSV/table snippets without an H1).",
    )
    ap.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
        help=f"Target maximum characters per chunk (default: {DEFAULT_MAX_CHARS}).",
    )
    ap.add_argument(
        "--query",
        default=None,
        help=(
            "Optional query for the offline keyword-overlap MOCK retrieval demo "
            "(NOT a real LlamaIndex retriever)."
        ),
    )
    ap.add_argument(
        "--top-k",
        type=int,
        default=3,
        help="Number of MOCK retrieval hits to print (default: 3).",
    )
    ap.add_argument(
        "--demo",
        action="store_true",
        help="Run an offline synthetic demo (generates sample .md, .txt, and .csv files).",
    )
    return ap.parse_args(argv)


def _process(
    input_dir: Path,
    out_dir: Path,
    args: argparse.Namespace,
    demo: bool,
) -> int:
    manifest_path = out_dir / "manifest.jsonl"
    chunks_path = out_dir / "chunks.jsonl"
    records, failures = ingest_folder(
        input_dir,
        out_dir,
        manifest_path,
        recursive=args.recursive,
        no_gate=args.no_gate or demo,
        chunks_path=chunks_path,
        max_chars=args.max_chars,
    )
    chunks = load_chunks(chunks_path)
    nodes = chunks_to_nodes(chunks)
    nodes_path = out_dir / OUTPUT_FILENAME
    write_jsonl([node.to_record() for node in nodes], nodes_path)

    prefix = "[DEMO] " if demo else ""
    print(f"{prefix}[MOCK] Converted {len(records)} file(s), {len(failures)} failed.")
    print(f"{prefix}[MOCK] Output dir: {out_dir}")
    print(f"{prefix}[MOCK] Chunks sidecar: {chunks_path} ({len(chunks)} chunk(s), max_chars={args.max_chars})")
    print(
        f"{prefix}[MOCK] {FRAMEWORK_LABEL} mock nodes "
        f"(未接真实 {FRAMEWORK_LABEL}): {nodes_path} ({len(nodes)} node(s))"
    )

    if args.query is not None:
        hits = mock_retrieve(nodes, args.query, top_k=args.top_k)
        print(
            f"[MOCK] Query={args.query!r} -> {len(hits)} hit(s) via keyword overlap "
            f"(NOT a real {FRAMEWORK_LABEL} retriever):"
        )
        for node in hits:
            print(
                f"  - {node.node_id} "
                f"headings={node.metadata['heading_path']}"
            )

    for src, err in failures:
        print(f"  [FAIL] {src}: {err}", file=sys.stderr)
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    configure_streams()
    args = parse_args(argv)
    if args.max_chars <= 0:
        print("Error: --max-chars must be a positive integer.", file=sys.stderr)
        return 2
    if args.top_k <= 0:
        print("Error: --top-k must be a positive integer.", file=sys.stderr)
        return 2

    print(f"[MOCK] {MOCK_NOTE}")

    if args.demo:
        with tempfile.TemporaryDirectory(prefix="omdt_rag_llamaindex_demo_") as tmp:
            demo_in = Path(tmp) / "input"
            _create_demo_inputs(demo_in)
            out_dir = Path(args.out) if args.out else Path(tmp) / "output"
            return _process(demo_in, out_dir, args, demo=True)

    if not args.input_dir:
        print("Error: input_dir is required unless --demo is specified.", file=sys.stderr)
        return 2
    input_dir = Path(args.input_dir)
    if not input_dir.exists() or not input_dir.is_dir():
        print(f"Error: input directory does not exist: {input_dir}", file=sys.stderr)
        return 2
    out_dir = Path(args.out) if args.out else input_dir / "rag_llamaindex_md"
    return _process(input_dir, out_dir, args, demo=False)


if __name__ == "__main__":
    raise SystemExit(main())
