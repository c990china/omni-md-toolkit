#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG ingestion example: convert a folder of documents to Markdown + JSONL metadata.

Uses only the Python standard library and ``omni-md-toolkit``.

Usage:
    # Offline synthetic demo (no external files required)
    python examples/rag_ingest.py --demo
    python examples/rag_ingest.py --demo -o ./rag_demo_out

    # Convert your own folder
    python examples/rag_ingest.py ./docs -o ./rag_out
    python examples/rag_ingest.py ./docs -o ./rag_out --recursive --jsonl ./rag_out/docs.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from omni_md_toolkit import cli

SUPPORTED_EXTS = {
    ".pdf", ".docx", ".doc", ".pptx", ".xlsx", ".xls", ".csv",
    ".html", ".htm", ".msg", ".epub", ".rtf", ".odt", ".txt", ".md",
    ".azw3", ".mobi", ".kf8",
}

_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
_FENCE_RE = re.compile(r"^\s*```.*$", re.M)


def extract_title(md_text: str) -> str | None:
    """Return the first Markdown heading text, or None if no heading exists."""
    in_fence = False
    for line in md_text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = _HEADING_RE.match(line)
        if m:
            return m.group(1).strip()
    return None


def plain_text_length(md_text: str) -> int:
    """Approximate plain-text character count (excluding Markdown syntax and whitespace)."""
    text = _COMMENT_RE.sub("", md_text)
    text = _FENCE_RE.sub("", text)
    text = _IMAGE_RE.sub(r"\1", text)
    text = _LINK_RE.sub(r"\1", text)

    lines = []
    for line in text.splitlines():
        if _TABLE_SEP_RE.match(line):
            continue
        line = re.sub(r"^\s{0,3}#{1,6}\s+", "", line)
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line)
        line = line.replace("|", " ").replace("`", "")
        line = re.sub(r"[*_~]+", "", line)
        lines.append(line)

    collapsed = re.sub(r"\s+", " ", "\n".join(lines)).strip()
    return len(collapsed)


def convert_one(src: Path, out_md: Path, no_gate: bool = False) -> tuple[bool, str]:
    """Convert a single document using omni-md-toolkit's convert script."""
    script = cli.scripts_dir() / "convert.py"
    cmd = [sys.executable, str(script), str(src), "-o", str(out_md)]
    if no_gate:
        cmd.append("--no-gate")
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode == 0 and out_md.is_file():
        return True, ""
    detail = (proc.stderr or proc.stdout).strip().splitlines()
    reason = detail[-1] if detail else f"exit code {proc.returncode}"
    return False, f"rc={proc.returncode}: {reason}"


def build_metadata(src: Path, out_md: Path) -> dict:
    """Build one JSONL metadata record for a converted Markdown document."""
    md_text = out_md.read_text(encoding="utf-8")
    return {
        "source": str(src),
        "output": str(out_md),
        "title": extract_title(md_text),
        "char_count": len(md_text),
        "plain_text_length": plain_text_length(md_text),
    }


def collect_sources(input_dir: Path, recursive: bool) -> list[Path]:
    pattern = "**/*" if recursive else "*"
    return sorted(
        p for p in input_dir.glob(pattern)
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
    )


def ingest_folder(
    input_dir: Path,
    out_dir: Path,
    jsonl_path: Path,
    recursive: bool = False,
    no_gate: bool = False,
) -> tuple[list[dict], list[tuple[Path, str]]]:
    """Convert supported files in input_dir to out_dir and write JSONL metadata."""
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)

    sources = collect_sources(input_dir, recursive=recursive)
    records: list[dict] = []
    failures: list[tuple[Path, str]] = []

    for src in sources:
        rel = src.relative_to(input_dir)
        out_md = (out_dir / rel).with_suffix(".md")
        out_md.parent.mkdir(parents=True, exist_ok=True)
        ok, err = convert_one(src, out_md, no_gate=no_gate)
        if not ok:
            failures.append((src, err))
            continue
        records.append(build_metadata(src, out_md))

    with jsonl_path.open("w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return records, failures


def _create_demo_inputs(demo_in: Path) -> None:
    """Create tiny synthetic documents offline for --demo mode."""
    demo_in.mkdir(parents=True, exist_ok=True)
    (demo_in / "overview.md").write_text(
        "# RAG Ingestion Overview\n\n"
        "Convert source documents into clean Markdown before chunking.\n\n"
        "| Field | Purpose |\n"
        "| --- | --- |\n"
        "| title | First heading for retrieval context |\n"
        "| char_count | Raw Markdown character length |\n",
        encoding="utf-8",
    )
    (demo_in / "中文说明.txt").write_text(
        "# 中文检索示例\n\n"
        "这是一份用于演示离线 RAG 预处理流程的合成文档。\n\n"
        "- 支持中文文件名与正文\n"
        "- 生成 JSONL 元数据清单\n",
        encoding="utf-8",
    )
    (demo_in / "metrics.csv").write_text(
        "module,docs,status\n"
        "ingest,2,ok\n"
        "metadata,2,ok\n",
        encoding="utf-8",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Convert a folder of documents to Markdown + JSONL metadata sidecar for RAG.",
    )
    ap.add_argument(
        "input_dir",
        nargs="?",
        help="Input directory containing documents to convert (omit when using --demo).",
    )
    ap.add_argument(
        "-o", "--out",
        default=None,
        help="Output directory for Markdown files (default: <input_dir>/rag_md or temp dir in --demo).",
    )
    ap.add_argument(
        "--jsonl",
        default=None,
        help="Path to JSONL metadata sidecar (default: <out>/manifest.jsonl).",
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
        "--demo",
        action="store_true",
        help="Run an offline synthetic demo (generates sample .md, .txt, and .csv files).",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass

    args = parse_args(argv)

    if args.demo:
        with tempfile.TemporaryDirectory(prefix="omdt_rag_demo_") as tmp:
            demo_in = Path(tmp) / "input"
            _create_demo_inputs(demo_in)
            out_dir = Path(args.out) if args.out else Path(tmp) / "output"
            jsonl_path = Path(args.jsonl) if args.jsonl else out_dir / "manifest.jsonl"
            records, failures = ingest_folder(
                demo_in,
                out_dir,
                jsonl_path,
                recursive=args.recursive,
                # CSV snippet has no H1; skip gate in demo so all 3 formats ingest cleanly.
                no_gate=True,
            )
            print(f"[DEMO] Converted {len(records)} file(s), {len(failures)} failed.")
            print(f"[DEMO] Output dir: {out_dir}")
            print(f"[DEMO] JSONL sidecar: {jsonl_path}")
            for rec in records:
                print(
                    f"  - {Path(rec['output']).name}: title={rec['title']!r}, "
                    f"chars={rec['char_count']}, plain={rec['plain_text_length']}"
                )
            for src, err in failures:
                print(f"  [FAIL] {src.name}: {err}", file=sys.stderr)
            return 0 if records and not failures else 1

    if not args.input_dir:
        print("Error: input_dir is required unless --demo is specified.", file=sys.stderr)
        return 2

    input_dir = Path(args.input_dir)
    if not input_dir.exists() or not input_dir.is_dir():
        print(f"Error: input directory does not exist: {input_dir}", file=sys.stderr)
        return 2

    out_dir = Path(args.out) if args.out else input_dir / "rag_md"
    jsonl_path = Path(args.jsonl) if args.jsonl else out_dir / "manifest.jsonl"
    records, failures = ingest_folder(
        input_dir,
        out_dir,
        jsonl_path,
        recursive=args.recursive,
        no_gate=args.no_gate,
    )
    print(f"Converted {len(records)} file(s), {len(failures)} failed.")
    print(f"JSONL sidecar: {jsonl_path}")
    for src, err in failures:
        print(f"[FAIL] {src}: {err}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
