# -*- coding: utf-8 -*-
"""golden 快照回归：对合成样例比对 reorganizer / chunk / md2html / md2docx 的稳定输出。

首次或有意调整输出时用 `pytest --update-snapshots` 重写快照。
"""
import importlib.util
import json
import difflib
from pathlib import Path

import pytest

from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_DIR = Path(__file__).resolve().parent / "snapshots"
SAMPLE_MD = SNAPSHOT_DIR / "basic.md"


def _update(request):
    return bool(request.config.getoption("--update-snapshots"))


def _compare_snapshot(path, actual, update):
    actual = actual.rstrip("\n") + "\n"
    if update:
        path.write_text(actual, encoding="utf-8", newline="\n")
        return
    expected = path.read_text(encoding="utf-8")
    if actual != expected:
        diff = "".join(difflib.unified_diff(
            expected.splitlines(keepends=True),
            actual.splitlines(keepends=True),
            fromfile=f"{path.name} (expected)",
            tofile=f"{path.name} (actual)",
        ))
        pytest.fail(f"快照不一致：{path}\n{diff}\n可用 pytest --update-snapshots 更新")


def _optional_script(name):
    path = REPO_ROOT / "scripts" / f"{name}.py"
    if not path.is_file():
        return None
    return load_script(name)


def _load_example(name):
    spec = importlib.util.spec_from_file_location(
        f"omdt_snapshot_{name}", REPO_ROOT / "examples" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_reorganizer_golden_snapshot(request):
    reorganizer = load_script("md_reorganizer")
    md = SAMPLE_MD.read_text(encoding="utf-8")
    actual = reorganizer.full_reorganize(md)
    _compare_snapshot(SNAPSHOT_DIR / "reorganizer.expected.md", actual, _update(request))


def test_chunk_structure_golden_snapshot(request):
    rag = _load_example("rag_ingest")
    md = SAMPLE_MD.read_text(encoding="utf-8")
    chunks = rag.chunk_markdown(md, source="basic.md", max_chars=120)
    payload = {
        "chunks": [
            {
                "heading_path": c["heading_path"],
                "chunk_index": c["chunk_index"],
                "char_count": c["char_count"],
                "text": c["text"],
            }
            for c in chunks
        ]
    }
    actual = json.dumps(payload, ensure_ascii=False, indent=2)
    _compare_snapshot(SNAPSHOT_DIR / "chunks.expected.json", actual, _update(request))


md2html = _optional_script("md2html")
md2docx = _optional_script("md2docx")


@pytest.mark.skipif(md2html is None, reason="依赖 scripts/md2html.py（反向导出 lane）")
def test_md2html_body_golden_snapshot(request):
    md = SAMPLE_MD.read_text(encoding="utf-8")
    body, _meta = md2html.render_markdown_body(md, base_dir=str(SNAPSHOT_DIR), toc=False)
    _compare_snapshot(SNAPSHOT_DIR / "md2html.expected.html", body, _update(request))


@pytest.mark.skipif(md2docx is None, reason="依赖 scripts/md2docx.py（反向导出 lane）")
def test_md2docx_structure_golden_snapshot(request):
    md = SAMPLE_MD.read_text(encoding="utf-8")
    doc = md2docx.build_document(md, base_dir=str(SNAPSHOT_DIR))
    payload = {
        "paragraphs": [[p.style.name, p.text] for p in doc.paragraphs],
        "tables": [
            [[cell.text for cell in row.cells] for row in table.rows]
            for table in doc.tables
        ],
    }
    actual = json.dumps(payload, ensure_ascii=False, indent=2)
    _compare_snapshot(SNAPSHOT_DIR / "md2docx.expected.json", actual, _update(request))
