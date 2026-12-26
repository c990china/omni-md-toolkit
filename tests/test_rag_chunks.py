"""Offline tests for heading-aware RAG chunking in examples/rag_ingest.py."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
RAG_SCRIPT = REPO_ROOT / "examples" / "rag_ingest.py"


def _load_rag():
    spec = importlib.util.spec_from_file_location("omdt_test_rag_ingest", RAG_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_chunk_heading_hierarchy_and_ignores_fence_headings():
    rag = _load_rag()
    md = (
        "# Guide\n\n"
        "## Setup\n\n"
        "Install the package.\n\n"
        "### Linux\n\n"
        "```bash\n"
        "# comment inside code fence is not a heading\n"
        "pip install omni-md-toolkit\n"
        "```\n\n"
        "## Usage\n\n"
        "Run the CLI.\n"
    )
    chunks = rag.chunk_markdown(md, source="guide.md", max_chars=1200)
    assert len(chunks) == 3
    assert [c["heading_path"] for c in chunks] == [
        ["Guide", "Setup"],
        ["Guide", "Setup", "Linux"],
        ["Guide", "Usage"],
    ]
    assert [c["chunk_index"] for c in chunks] == [0, 1, 2]
    assert all(c["source"] == "guide.md" for c in chunks)
    assert all(c["char_count"] == len(c["text"]) for c in chunks)
    assert "# comment inside code fence is not a heading" in chunks[1]["text"]


def test_chunk_splits_long_section_respecting_max_chars():
    rag = _load_rag()
    p1 = "Alpha paragraph " * 5
    p2 = "Beta paragraph " * 5
    p3 = "Gamma paragraph " * 5
    md = f"# Long Section\n\n{p1.strip()}\n\n{p2.strip()}\n\n{p3.strip()}\n"
    chunks = rag.chunk_markdown(md, source="long.md", max_chars=110)
    assert len(chunks) >= 3
    for ch in chunks:
        assert ch["heading_path"] == ["Long Section"]
        assert ch["char_count"] <= 110
        assert ch["char_count"] == len(ch["text"])
    combined = "\n".join(c["text"] for c in chunks)
    assert p1.strip() in combined and p2.strip() in combined and p3.strip() in combined


def test_chunk_keeps_oversized_code_fence_intact():
    rag = _load_rag()
    code_body = "\n".join(f"line_{i} = {i}" for i in range(25))
    fence = f"```python\n{code_body}\n```"
    md = f"# Code Doc\n\nIntro line.\n\n{fence}\n\nOutro line.\n"
    chunks = rag.chunk_markdown(md, source="code.md", max_chars=80)
    code_chunks = [c for c in chunks if "```python" in c["text"]]
    assert len(code_chunks) == 1
    assert code_chunks[0]["text"] == fence
    assert code_chunks[0]["heading_path"] == ["Code Doc"]
    assert code_chunks[0]["char_count"] > 80


def test_chunk_keeps_oversized_table_intact():
    rag = _load_rag()
    rows = ["| Key | Value |", "| --- | --- |"] + [f"| key_{i} | value_{i} |" for i in range(15)]
    table = "\n".join(rows)
    md = f"# Table Doc\n\n{table}\n"
    chunks = rag.chunk_markdown(md, source="table.md", max_chars=80)
    assert len(chunks) == 1
    assert chunks[0]["text"] == table
    assert chunks[0]["heading_path"] == ["Table Doc"]
    assert chunks[0]["char_count"] > 80


def test_chunk_empty_document_returns_empty_list():
    rag = _load_rag()
    assert rag.chunk_markdown("", source="empty.md") == []
    assert rag.chunk_markdown("   \n\n\t\n", source="ws.md") == []


def test_chunk_invalid_max_chars_raises():
    rag = _load_rag()
    with pytest.raises(ValueError, match="positive integer"):
        rag.chunk_markdown("# Title\n\nBody.\n", source="x.md", max_chars=0)


def test_rag_ingest_demo_with_chunks_produces_chunks_jsonl(tmp_path):
    out_dir = tmp_path / "rag_chunks_out"
    proc = subprocess.run(
        [sys.executable, str(RAG_SCRIPT), "--demo", "--chunks", "--max-chars", "200", "-o", str(out_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    chunks_file = out_dir / "chunks.jsonl"
    assert chunks_file.is_file()
    rows = [json.loads(line) for line in chunks_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) >= 3
    required_keys = {"text", "heading_path", "source", "chunk_index", "char_count"}
    for row in rows:
        assert required_keys <= row.keys()
        assert isinstance(row["heading_path"], list)
        assert row["char_count"] == len(row["text"])
        assert row["char_count"] > 0
    assert any(row["heading_path"] == ["RAG Ingestion Overview", "Fields"] for row in rows)
    assert any(row["heading_path"] == ["RAG Ingestion Overview", "Quick Start"] for row in rows)


def test_rag_ingest_demo_without_chunks_skips_chunks_jsonl(tmp_path):
    out_dir = tmp_path / "rag_no_chunks_out"
    proc = subprocess.run(
        [sys.executable, str(RAG_SCRIPT), "--demo", "-o", str(out_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert (out_dir / "manifest.jsonl").is_file()
    assert not (out_dir / "chunks.jsonl").exists()


def test_rag_ingest_rejects_non_positive_max_chars(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(RAG_SCRIPT), "--demo", "--chunks", "--max-chars", "0", "-o", str(tmp_path / "bad")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 2
