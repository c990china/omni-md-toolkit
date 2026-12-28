"""Tests for the real optional RAG adapters (LangChain / LlamaIndex / Haystack).

Third-party frameworks are never installed or contacted: fake modules are
injected through ``sys.modules`` to verify field mapping and error messages.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from omni_md_toolkit.chunking import approx_token_count, chunk_markdown

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = REPO_ROOT / "examples" / "integrations"
REQUIRED_META_KEYS = {
    "source", "heading_path", "chunk_index", "char_start", "char_end", "token_count",
}


class FakeLangChainDocument:
    def __init__(self, page_content, metadata):
        self.page_content = page_content
        self.metadata = metadata


class FakeLlamaDocument:
    def __init__(self, text, metadata):
        self.text = text
        self.metadata = metadata


class FakeHaystackDocument:
    def __init__(self, content, meta):
        self.content = content
        self.meta = meta


def install_fake_langchain(monkeypatch):
    docs_mod = types.ModuleType("langchain_core.documents")
    docs_mod.Document = FakeLangChainDocument
    pkg = types.ModuleType("langchain_core")
    pkg.__path__ = []
    pkg.documents = docs_mod
    monkeypatch.setitem(sys.modules, "langchain_core", pkg)
    monkeypatch.setitem(sys.modules, "langchain_core.documents", docs_mod)


def install_fake_llama(monkeypatch):
    pkg = types.ModuleType("llama_index")
    pkg.__path__ = []
    core = types.ModuleType("llama_index.core")
    core.__path__ = []
    schema = types.ModuleType("llama_index.core.schema")
    schema.Document = FakeLlamaDocument
    pkg.core = core
    core.schema = schema
    monkeypatch.setitem(sys.modules, "llama_index", pkg)
    monkeypatch.setitem(sys.modules, "llama_index.core", core)
    monkeypatch.setitem(sys.modules, "llama_index.core.schema", schema)


def install_fake_haystack(monkeypatch):
    mod = types.ModuleType("haystack")
    mod.Document = FakeHaystackDocument
    monkeypatch.setitem(sys.modules, "haystack", mod)


def block_modules(monkeypatch, names):
    for name in names:
        monkeypatch.setitem(sys.modules, name, None)


def load_example_module(filename):
    path = EXAMPLES_DIR / filename
    name = f"omdt_test_integration_example_{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


SAMPLE_MD = (
    "# Guide\n\n"
    "Intro paragraph.\n\n"
    "## Setup\n\n"
    "Install the package with pip.\n\n"
    "### Details\n\n"
    "Details paragraph.\n\n"
    "## Usage\n\n"
    "Run the command.\n"
)


def write_sample(tmp_path, name="guide.md", text=SAMPLE_MD):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- laziness / packaging


def test_integrations_package_is_lazy_and_core_stays_dependency_free():
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT / 'src')!r})\n"
        "import omni_md_toolkit\n"
        "import omni_md_toolkit.integrations as integrations\n"
        "assert 'OmniMdLoader' not in vars(integrations)\n"
        "assert 'OmniMdReader' not in vars(integrations)\n"
        "assert 'OmniMdConverter' not in vars(integrations)\n"
        "for mod in ('langchain_core', 'llama_index', 'haystack'):\n"
        "    assert mod not in sys.modules, mod\n"
        "print('ok')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert proc.stdout.strip() == "ok"


def test_integrations_init_exports_three_entry_points():
    from omni_md_toolkit.integrations import (
        OmniMdConverter,
        OmniMdLoader,
        OmniMdReader,
    )

    assert OmniMdLoader.__name__ == "OmniMdLoader"
    assert OmniMdReader.__name__ == "OmniMdReader"
    assert OmniMdConverter.__name__ == "OmniMdConverter"
    with pytest.raises(AttributeError):
        from omni_md_toolkit import integrations

        getattr(integrations, "DoesNotExist")


def test_pyproject_declares_rag_extra():
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "rag = [" in text
    for requirement in (
        "langchain-core>=0.2",
        "llama-index-core>=0.10",
        "haystack-ai>=2.0",
    ):
        assert requirement in text


# ---------------------------------------------------------------- LangChain


def test_langchain_loader_maps_chunks_to_documents(tmp_path, monkeypatch):
    install_fake_langchain(monkeypatch)
    source = write_sample(tmp_path)
    loader = __import__(
        "omni_md_toolkit.integrations.langchain", fromlist=["OmniMdLoader"]
    ).OmniMdLoader(source, chunk={"max_chars": 2000})

    documents = loader.load()
    expected = chunk_markdown(SAMPLE_MD, max_chars=2000)
    assert len(documents) == len(expected) >= 2
    assert all(isinstance(doc, FakeLangChainDocument) for doc in documents)

    for index, (doc, chunk) in enumerate(zip(documents, expected)):
        assert doc.page_content == chunk.text
        assert doc.page_content == SAMPLE_MD[chunk.char_start:chunk.char_end]
        assert REQUIRED_META_KEYS <= set(doc.metadata)
        assert doc.metadata == {
            "source": str(source),
            "heading_path": chunk.heading_path,
            "chunk_index": index,
            "char_start": chunk.char_start,
            "char_end": chunk.char_end,
            "token_count": approx_token_count(chunk.text),
        }
    assert documents[0].metadata["heading_path"] == ["Guide", "Setup"]
    assert documents[-1].metadata["heading_path"] == ["Guide", "Usage"]


def test_langchain_lazy_load_is_iterator_and_repeatable(tmp_path, monkeypatch):
    install_fake_langchain(monkeypatch)
    source = write_sample(tmp_path)
    loader = __import__(
        "omni_md_toolkit.integrations.langchain", fromlist=["OmniMdLoader"]
    ).OmniMdLoader(source, chunk=2000)

    lazy = loader.lazy_load()
    assert iter(lazy) is lazy
    first = list(lazy)
    second = loader.load()
    assert [d.page_content for d in first] == [d.page_content for d in second]
    assert len(first) == len(second) == len(chunk_markdown(SAMPLE_MD, max_chars=2000))


def test_langchain_directory_recursion_and_order(tmp_path, monkeypatch):
    install_fake_langchain(monkeypatch)
    write_sample(tmp_path, "b.md", "# B\n\n## One\n\nBeta.\n")
    write_sample(tmp_path, "a.md", "# A\n\n## One\n\nAlpha.\n")
    write_sample(tmp_path, tmp_path / "sub" / "c.md", "# C\n\n## One\n\nGamma.\n")
    write_sample(tmp_path, tmp_path / "sub" / "ignored.txt", "not markdown")

    from omni_md_toolkit.integrations.langchain import OmniMdLoader

    docs = OmniMdLoader(tmp_path).load()
    sources = [doc.metadata["source"] for doc in docs]
    assert sources == [
        str(tmp_path / "a.md"),
        str(tmp_path / "b.md"),
        str(tmp_path / "sub" / "c.md"),
    ]
    assert [doc.metadata["chunk_index"] for doc in docs] == [0, 0, 0]

    shallow = OmniMdLoader(tmp_path, recursive=False).load()
    assert [doc.metadata["source"] for doc in shallow] == [
        str(tmp_path / "a.md"),
        str(tmp_path / "b.md"),
    ]


def test_langchain_chunk_argument_forms(tmp_path, monkeypatch):
    install_fake_langchain(monkeypatch)
    source = write_sample(tmp_path)
    from omni_md_toolkit.integrations.langchain import OmniMdLoader

    by_chars = OmniMdLoader(source, chunk=120).load()
    expected_chars = chunk_markdown(SAMPLE_MD, max_chars=120, overlap_chars=200)
    assert [d.page_content for d in by_chars] == [c.text for c in expected_chars]

    by_strategy = OmniMdLoader(source, chunk="chars").load()
    expected_strategy = chunk_markdown(SAMPLE_MD, strategy="chars")
    assert [d.page_content for d in by_strategy] == [c.text for c in expected_strategy]

    by_token = OmniMdLoader(source, chunk={"strategy": "token", "max_tokens": 20}).load()
    expected_token = chunk_markdown(SAMPLE_MD, strategy="token", max_tokens=20)
    assert [d.page_content for d in by_token] == [c.text for c in expected_token]


def test_langchain_empty_input_directory_and_missing_path(tmp_path, monkeypatch):
    install_fake_langchain(monkeypatch)
    from omni_md_toolkit.integrations.langchain import OmniMdLoader

    empty_file = tmp_path / "empty.md"
    empty_file.write_text("", encoding="utf-8")
    whitespace_file = tmp_path / "whitespace.md"
    whitespace_file.write_text("   \n\t\n", encoding="utf-8")
    assert OmniMdLoader(empty_file).load() == []
    assert OmniMdLoader(whitespace_file).load() == []

    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    assert OmniMdLoader(empty_dir).load() == []

    with pytest.raises(FileNotFoundError, match="输入路径不存在"):
        OmniMdLoader(tmp_path / "missing.md").load()

    with pytest.raises(ValueError):
        OmniMdLoader("")
    with pytest.raises(TypeError):
        OmniMdLoader(empty_file, chunk=True)
    with pytest.raises(ValueError):
        OmniMdLoader(empty_file, chunk=0)


def test_langchain_missing_dependency_message(tmp_path, monkeypatch):
    block_modules(monkeypatch, ["langchain_core", "langchain_core.documents"])
    source = write_sample(tmp_path)
    from omni_md_toolkit.integrations.langchain import OmniMdLoader

    loader = OmniMdLoader(source)
    with pytest.raises(ImportError, match=r"langchain-core") as excinfo:
        loader.load()
    assert "omni-md-toolkit[rag]" in str(excinfo.value)
    with pytest.raises(ImportError, match=r"omni-md-toolkit\[rag\]"):
        loader.lazy_load()


# ---------------------------------------------------------------- LlamaIndex


def test_llamaindex_reader_maps_chunks_to_documents(tmp_path, monkeypatch):
    install_fake_llama(monkeypatch)
    source = write_sample(tmp_path)
    from omni_md_toolkit.integrations.llama_index import OmniMdReader

    documents = OmniMdReader(source, chunk={"max_chars": 2000}).load_data()
    expected = chunk_markdown(SAMPLE_MD, max_chars=2000)
    assert len(documents) == len(expected) >= 2
    assert all(isinstance(doc, FakeLlamaDocument) for doc in documents)

    for index, (doc, chunk) in enumerate(zip(documents, expected)):
        assert doc.text == chunk.text
        assert doc.text == SAMPLE_MD[chunk.char_start:chunk.char_end]
        assert doc.metadata == {
            "source": str(source),
            "heading_path": chunk.heading_path,
            "chunk_index": index,
            "char_start": chunk.char_start,
            "char_end": chunk.char_end,
            "token_count": approx_token_count(chunk.text),
        }


def test_llamaindex_reader_directory_override_and_lazy(tmp_path, monkeypatch):
    install_fake_llama(monkeypatch)
    write_sample(tmp_path, tmp_path / "nested" / "one.md", "# One\n\n## S\n\nBody one.\n")
    write_sample(tmp_path, tmp_path / "nested" / "two.md", "# Two\n\n## S\n\nBody two.\n")
    from omni_md_toolkit.integrations.llama_index import OmniMdReader

    reader = OmniMdReader()
    lazy = reader.lazy_load_data(tmp_path / "nested")
    assert iter(lazy) is lazy
    docs = list(lazy)
    assert [Path(d.metadata["source"]).name for d in docs] == ["one.md", "two.md"]
    assert [d.metadata["chunk_index"] for d in docs] == [0, 0]

    with pytest.raises(ValueError):
        reader.load_data()

    empty = tmp_path / "empty.md"
    empty.write_text("", encoding="utf-8")
    assert OmniMdReader(empty).load_data() == []


def test_llamaindex_missing_dependency_message(tmp_path, monkeypatch):
    block_modules(
        monkeypatch,
        ["llama_index", "llama_index.core", "llama_index.core.schema"],
    )
    source = write_sample(tmp_path)
    from omni_md_toolkit.integrations.llama_index import OmniMdReader

    with pytest.raises(ImportError, match=r"llama-index-core") as excinfo:
        OmniMdReader(source).load_data()
    assert "omni-md-toolkit[rag]" in str(excinfo.value)


# ---------------------------------------------------------------- Haystack


def test_haystack_converter_returns_content_meta_dicts(tmp_path, monkeypatch):
    install_fake_haystack(monkeypatch)
    source = write_sample(tmp_path)
    from omni_md_toolkit.integrations.haystack import OmniMdConverter

    converter = OmniMdConverter(source, chunk={"max_chars": 2000})
    rows = converter.convert()
    expected = chunk_markdown(SAMPLE_MD, max_chars=2000)
    assert len(rows) == len(expected) >= 2
    for index, (row, chunk) in enumerate(zip(rows, expected)):
        assert set(row) == {"content", "meta"}
        assert row["content"] == chunk.text
        assert row["meta"] == {
            "source": str(source),
            "heading_path": chunk.heading_path,
            "chunk_index": index,
            "char_start": chunk.char_start,
            "char_end": chunk.char_end,
            "token_count": approx_token_count(chunk.text),
        }
    assert converter.run() == rows

    documents = converter.to_documents()
    assert len(documents) == len(rows)
    assert all(isinstance(doc, FakeHaystackDocument) for doc in documents)
    assert [(doc.content, doc.meta) for doc in documents] == [
        (row["content"], row["meta"]) for row in rows
    ]


def test_haystack_converter_directory_override_and_empty(tmp_path, monkeypatch):
    install_fake_haystack(monkeypatch)
    write_sample(tmp_path, tmp_path / "docs" / "x.md", "# X\n\n## S\n\nBody.\n")
    from omni_md_toolkit.integrations.haystack import OmniMdConverter

    converter = OmniMdConverter()
    rows = converter.convert(tmp_path / "docs")
    assert len(rows) == 1
    assert rows[0]["meta"]["heading_path"] == ["X", "S"]

    with pytest.raises(ValueError):
        converter.convert()

    empty = tmp_path / "empty.md"
    empty.write_text(" \n", encoding="utf-8")
    assert OmniMdConverter(empty).convert() == []


def test_haystack_missing_dependency_message(tmp_path, monkeypatch):
    block_modules(monkeypatch, ["haystack"])
    source = write_sample(tmp_path)
    from omni_md_toolkit.integrations.haystack import OmniMdConverter

    with pytest.raises(ImportError, match=r"haystack-ai") as excinfo:
        OmniMdConverter(source).convert()
    assert "omni-md-toolkit[rag]" in str(excinfo.value)
    with pytest.raises(ImportError, match=r"omni-md-toolkit\[rag\]"):
        OmniMdConverter(source).to_documents()


# ---------------------------------------------------------------- examples


EXAMPLES = [
    ("langchain_example.py", "LangChain", install_fake_langchain),
    ("llama_index_example.py", "LlamaIndex", install_fake_llama),
    ("haystack_example.py", "Haystack", install_fake_haystack),
]


@pytest.mark.parametrize("filename,label,installer", EXAMPLES)
def test_integration_example_runs_with_fake_framework(filename, label, installer, monkeypatch):
    installer(monkeypatch)
    mod = load_example_module(filename)
    assert mod.main() == 0


@pytest.mark.parametrize("filename,label,installer", EXAMPLES)
def test_integration_example_missing_framework_exits_zero_with_hint(filename, label, installer):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "cp1252"
    proc = subprocess.run(
        [sys.executable, str(EXAMPLES_DIR / filename)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    if "Loaded" not in proc.stdout:
        assert "omni-md-toolkit[rag]" in proc.stdout
        assert label in proc.stdout


def test_integrations_examples_readme_index_exists_and_linked():
    index = (EXAMPLES_DIR / "README.md").read_text(encoding="utf-8")
    for filename in (
        "langchain_example.py",
        "llama_index_example.py",
        "haystack_example.py",
    ):
        assert filename in index
    assert "omni-md-toolkit[rag]" in index

    examples_index = (REPO_ROOT / "examples" / "README.md").read_text(encoding="utf-8")
    assert "integrations/README.md" in examples_index
