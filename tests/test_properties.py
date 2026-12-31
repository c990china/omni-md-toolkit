# -*- coding: utf-8 -*-
"""基于 hypothesis 的属性测试：幂等、不丢内容、HTML 转义安全、分块字符覆盖无洞。"""
import html
import importlib
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parents[1]

reorganizer = load_script("md_reorganizer")

TOKENS = st.text(
    alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Lo")),
    min_size=1,
    max_size=10,
)

CJK_AND_WORD = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]")


def _visible_chars(text):
    return set(CJK_AND_WORD.findall(text))


@st.composite
def markdown_documents(draw):
    """生成含标题、列表、表格、代码围栏与中文段落的随机 Markdown。"""
    tokens = draw(st.lists(TOKENS, min_size=2, max_size=10, unique=True))
    lines = []

    title = tokens[0]
    lines += ["# " + title, ""]

    for tok in tokens[1:]:
        lines.append("- " + tok)
    lines.append("")

    if len(tokens) >= 4:
        cols = tokens[:3]
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("| --- | --- | --- |")
        lines.append("| " + " | ".join(tokens[3:6] or cols) + " |")
        lines.append("")

    fence_body = draw(st.lists(TOKENS, min_size=1, max_size=4))
    lines += ["```text", *fence_body, "```", ""]

    paragraph = "".join(draw(st.lists(TOKENS, min_size=1, max_size=5)))
    lines += ["中文" + paragraph + "内容", ""]

    return "\n".join(lines)


# ---------------------------------------------------------------- md_reorganizer

@settings(max_examples=60, deadline=None)
@given(markdown_documents())
def test_reorganizer_is_idempotent(md_text):
    once = reorganizer.full_reorganize(md_text)
    twice = reorganizer.full_reorganize(once)
    assert twice == once


@settings(max_examples=60, deadline=None)
@given(markdown_documents())
def test_reorganizer_preserves_visible_characters(md_text):
    before = _visible_chars(md_text)
    after = _visible_chars(reorganizer.full_reorganize(md_text, dedup=False))
    assert before <= after


# ---------------------------------------------------------------- md2html 转义

def _load_optional_script(name):
    path = REPO_ROOT / "scripts" / f"{name}.py"
    if not path.is_file():
        return None
    return load_script(name)


def _load_optional_module(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


md2html = _load_optional_script("md2html")
chunking = _load_optional_module("omni_md_toolkit.chunking")


class _TextCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.data = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.data.append(data)


ESCAPE_CHARS = st.text(
    alphabet=st.sampled_from(list("ab<> &\"'中文")),
    min_size=1,
    max_size=40,
)


@pytest.mark.skipif(md2html is None, reason="依赖 scripts/md2html.py（反向导出 lane）")
@settings(max_examples=60, deadline=None)
@given(ESCAPE_CHARS)
def test_md2html_escapes_untrusted_text(text):
    source = text.strip()
    if not source:
        return
    wrapped = "前缀" + source + "后缀"
    body_html, _meta = md2html.render_markdown_body(wrapped, toc=False)
    parser = _TextCollector()
    parser.feed(body_html)
    assert {tag for tag, _ in parser.tags} == {"p"}
    assert wrapped in "".join(parser.data)
    assert html.escape(wrapped, quote=False) in body_html


# ---------------------------------------------------------------- chunking 覆盖

@pytest.mark.skipif(chunking is None, reason="依赖 omni_md_toolkit.chunking（RAG 分块 lane）")
@settings(max_examples=60, deadline=None)
@given(
    st.text(alphabet=list("abc中文分块测试数据\n\n 标题段落内容。"), min_size=1, max_size=200),
    st.integers(min_value=8, max_value=80),
)
def test_chunking_char_ranges_cover_text_without_gaps(text, max_chars):
    chunks = chunking.chunk_markdown(
        text, strategy="chars", max_chars=max_chars, overlap_chars=0,
    )
    if not text.strip():
        assert chunks == []
        return
    rebuilt = "".join(text[c.char_start:c.char_end] for c in chunks)
    assert rebuilt == text
    cursor = 0
    for c in chunks:
        assert c.char_start == cursor
        assert c.char_end > c.char_start
        assert text[c.char_start:c.char_end] == c.text
        cursor = c.char_end
    assert cursor == len(text)
