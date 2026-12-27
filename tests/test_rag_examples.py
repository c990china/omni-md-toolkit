"""Offline tests for the MOCK LangChain / LlamaIndex / Haystack RAG examples."""
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = REPO_ROOT / "examples"

_MODULE_CACHE: dict[str, object] = {}

FRAMEWORKS = {
    "langchain": {
        "module": "rag_langchain",
        "framework_label": "LangChain",
        "output": "langchain_documents.jsonl",
        "text_field": "page_content",
        "meta_field": "metadata",
        "id_field": None,
    },
    "llamaindex": {
        "module": "rag_llamaindex",
        "framework_label": "LlamaIndex",
        "output": "llamaindex_nodes.jsonl",
        "text_field": "text",
        "meta_field": "metadata",
        "id_field": "node_id",
    },
    "haystack": {
        "module": "rag_haystack",
        "framework_label": "Haystack",
        "output": "haystack_documents.jsonl",
        "text_field": "content",
        "meta_field": "meta",
        "id_field": "id",
    },
}


def load_example(name: str):
    """Load an examples/<name>.py module once via file path."""
    if name in _MODULE_CACHE:
        return _MODULE_CACHE[name]
    if str(EXAMPLES) not in sys.path:
        sys.path.insert(0, str(EXAMPLES))
    spec = importlib.util.spec_from_file_location(f"omdt_test_example_{name}", EXAMPLES / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    _MODULE_CACHE[name] = mod
    return mod


def run_example(module_name: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(EXAMPLES / f"{module_name}.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


@pytest.mark.parametrize("fw", list(FRAMEWORKS))
def test_framework_example_is_importable_and_labeled_mock(fw):
    cfg = FRAMEWORKS[fw]
    mod = load_example(cfg["module"])
    assert callable(mod.chunks_to_documents)
    assert callable(mod.chunk_markdown_to_documents)
    assert callable(mod.mock_retrieve)
    assert callable(mod.main)
    assert mod.FRAMEWORK == fw
    assert "mock" in mod.MOCK_NOTE.lower()
    assert "未接真实" in mod.MOCK_NOTE
    assert cfg["framework_label"] in mod.MOCK_NOTE
    assert mod.mock_retrieve([], "anything") == []


def test_examples_index_lists_all_examples_and_mock_status():
    index = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    for filename in (
        "rag_ingest.py",
        "rag_langchain.py",
        "rag_llamaindex.py",
        "rag_haystack.py",
        "rag_mock_common.py",
    ):
        assert filename in index
    assert "mock" in index.lower()
    assert "未接真实" in index
    assert "LangChain" in index and "LlamaIndex" in index and "Haystack" in index
    assert "python examples/rag_langchain.py --demo" in index
    assert "--max-chars" in index


@pytest.mark.parametrize("fw", list(FRAMEWORKS))
def test_examples_do_not_import_real_frameworks(fw):
    cfg = FRAMEWORKS[fw]
    source = (EXAMPLES / f"{cfg['module']}.py").read_text(encoding="utf-8")
    assert not re.search(
        r"^\s*(?:from|import)\s+(?:langchain|llama_index|haystack)\b",
        source,
        re.MULTILINE,
    ), f"{cfg['module']}.py must stay mock-only and must not import a real framework"


@pytest.mark.parametrize("fw", list(FRAMEWORKS))
def test_chunk_markdown_to_mock_documents_contract(fw):
    cfg = FRAMEWORKS[fw]
    mod = load_example(cfg["module"])
    md = "# Guide\n\n## Setup\n\nInstall the package.\n\n## Usage\n\nRun the CLI.\n"
    docs = mod.chunk_markdown_to_documents(md, source="guide.md", max_chars=1200)
    assert len(docs) == 2

    ids = []
    for doc, expected_path, expected_text in zip(
        docs,
        [["Guide", "Setup"], ["Guide", "Usage"]],
        ["## Setup\n\nInstall the package.", "## Usage\n\nRun the CLI."],
    ):
        assert getattr(doc, cfg["text_field"]) == expected_text
        meta = getattr(doc, cfg["meta_field"])
        assert meta["source"] == "guide.md"
        assert meta["heading_path"] == expected_path
        assert meta["char_count"] == len(expected_text)
        assert meta["framework"] == fw
        assert meta["mock"] is True

        record = doc.to_record()
        assert record["framework"] == fw
        assert record["mock"] is True
        assert "mock" in record["mock_note"].lower()
        assert "未接真实" in record["mock_note"]
        assert cfg["framework_label"] in record["mock_note"]
        assert record[cfg["text_field"]] == expected_text
        assert record[cfg["meta_field"]] == meta

        if cfg["id_field"] is not None:
            doc_id = record[cfg["id_field"]]
            assert isinstance(doc_id, str) and doc_id
            assert "guide.md" in doc_id
            ids.append(doc_id)
    if cfg["id_field"] is not None:
        assert len(ids) == len(set(ids))


@pytest.mark.parametrize("fw", list(FRAMEWORKS))
def test_framework_boundary_empty_and_invalid_max_chars(fw):
    mod = load_example(FRAMEWORKS[fw]["module"])
    assert mod.chunk_markdown_to_documents("", source="empty.md") == []
    assert mod.chunk_markdown_to_documents("   \n\t\n", source="ws.md") == []
    with pytest.raises(ValueError, match="positive integer"):
        mod.chunk_markdown_to_documents("# T\n\nBody.\n", source="x.md", max_chars=0)


@pytest.mark.parametrize("fw", list(FRAMEWORKS))
def test_mock_retrieval_keyword_overlap_and_boundaries(fw):
    cfg = FRAMEWORKS[fw]
    mod = load_example(cfg["module"])
    md = (
        "# Guide\n\n"
        "alpha beta alpha\n\n"
        "## Other\n\n"
        "gamma delta\n\n"
        "## Third\n\n"
        "alpha appears once here\n"
    )
    docs = mod.chunk_markdown_to_documents(md, source="doc.md", max_chars=200)
    hits = mod.mock_retrieve(docs, "alpha", top_k=1)
    assert len(hits) == 1
    assert "alpha beta alpha" in getattr(hits[0], cfg["text_field"])
    assert mod.mock_retrieve(docs, "   ", top_k=3) == []
    assert mod.mock_retrieve(docs, "zzzz-no-match", top_k=3) == []
    with pytest.raises(ValueError, match="positive integer"):
        mod.mock_retrieve(docs, "alpha", top_k=0)


def test_shared_load_chunks_validates_jsonl_contract(tmp_path):
    common = load_example("rag_mock_common")
    good = {"text": "abc", "heading_path": ["H"], "source": "a.md", "chunk_index": 0, "char_count": 3}
    valid_path = tmp_path / "chunks.jsonl"
    valid_path.write_text(
        "\n" + json.dumps(good, ensure_ascii=False) + "\n\n",
        encoding="utf-8",
    )
    loaded = common.load_chunks(valid_path)
    assert loaded == [good]

    cases = [
        ("not-json\n", "invalid JSON"),
        ('[1, 2]\n', "expected JSON object"),
        (json.dumps({"text": "abc", "source": "a.md"}) + "\n", "missing required field"),
        (json.dumps({**good, "char_count": 99}) + "\n", "char_count"),
        (json.dumps({**good, "text": 123, "char_count": 3}) + "\n", "'text' must be a string"),
        (json.dumps({**good, "heading_path": "H"}) + "\n", "heading_path"),
    ]
    for content, expected_error in cases:
        bad_path = tmp_path / "bad.jsonl"
        bad_path.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError, match=expected_error):
            common.load_chunks(bad_path)


def test_shared_load_chunks_error_includes_line_number(tmp_path):
    common = load_example("rag_mock_common")
    path = tmp_path / "chunks.jsonl"
    good = json.dumps(
        {"text": "x", "heading_path": [], "source": "x.md", "chunk_index": 0, "char_count": 1}
    )
    path.write_text(good + "\n{bad}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r":2: invalid JSON"):
        common.load_chunks(path)


@pytest.mark.parametrize("fw", list(FRAMEWORKS))
def test_demo_cli_emits_mock_contract_and_chunks(fw, tmp_path):
    cfg = FRAMEWORKS[fw]
    common = load_example("rag_mock_common")
    out_dir = tmp_path / f"{fw}_out"
    proc = run_example(
        cfg["module"],
        "--demo",
        "-o",
        str(out_dir),
        "--max-chars",
        "200",
        "--query",
        "chunk",
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "[MOCK]" in proc.stdout
    assert "未接真实" in proc.stdout
    assert "NOT a real" in proc.stdout

    assert (out_dir / "manifest.jsonl").is_file()
    chunks = common.load_chunks(out_dir / "chunks.jsonl")
    assert len(chunks) >= 3
    assert all(ch["char_count"] <= 200 or "```" in ch["text"] for ch in chunks)

    docs_path = out_dir / cfg["output"]
    assert docs_path.is_file()
    records = [
        json.loads(line)
        for line in docs_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(records) == len(chunks)
    seen_ids = set()
    for record, chunk in zip(records, chunks):
        assert record["framework"] == fw
        assert record["mock"] is True
        assert "mock" in record["mock_note"].lower()
        assert "未接真实" in record["mock_note"]
        assert cfg["framework_label"] in record["mock_note"]
        assert record[cfg["text_field"]] == chunk["text"]
        meta = record[cfg["meta_field"]]
        assert meta["source"] == chunk["source"]
        assert meta["heading_path"] == chunk["heading_path"]
        assert meta["chunk_index"] == chunk["chunk_index"]
        assert meta["char_count"] == chunk["char_count"]
        assert meta["framework"] == fw
        assert meta["mock"] is True
        if cfg["id_field"] is not None:
            seen_ids.add(record[cfg["id_field"]])
    if cfg["id_field"] is not None:
        assert len(seen_ids) == len(records)


@pytest.mark.parametrize("fw", list(FRAMEWORKS))
def test_demo_cli_rejects_invalid_numeric_options(fw, tmp_path):
    cfg = FRAMEWORKS[fw]
    out_dir = tmp_path / f"{fw}_bad"
    proc = run_example(cfg["module"], "--demo", "--max-chars", "0", "-o", str(out_dir))
    assert proc.returncode == 2
    assert not out_dir.exists()

    proc = run_example(cfg["module"], "--demo", "--top-k", "0", "-o", str(out_dir))
    assert proc.returncode == 2
    assert not out_dir.exists()


@pytest.mark.parametrize("fw", list(FRAMEWORKS))
def test_cli_rejects_missing_input_dir(fw):
    cfg = FRAMEWORKS[fw]
    proc = run_example(cfg["module"])
    assert proc.returncode == 2
    proc = run_example(cfg["module"], "does-not-exist-dir")
    assert proc.returncode == 2
