# -*- coding: utf-8 -*-
"""中文 RAG：CJK 感知分块边界 + 中文 Markdown 规范化。"""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import load_script

from omni_md_toolkit.chunking import check_coverage, chunk_markdown

REPO_ROOT = Path(__file__).resolve().parents[1]
CHUNK_SCRIPT = REPO_ROOT / "scripts" / "chunk.py"
NORMALIZE_SCRIPT = REPO_ROOT / "scripts" / "normalize_md.py"


def _is_cjk(ch):
    cp = ord(ch)
    return (0x3400 <= cp <= 0x4DBF or 0x4E00 <= cp <= 0x9FFF
            or 0xF900 <= cp <= 0xFAFF or 0x20000 <= cp <= 0x2A6DF
            or 0x30000 <= cp <= 0x3134F)


def _run_script(script, *args):
    return subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


# ---------------------------------------------------------------- CJK 分块

def test_cjk_long_paragraph_breaks_at_sentence_punctuation():
    sentences = [
        "这是第一句用于测试中文分块边界，包含逗号和句号。",
        "第二句同样是一个比较长的中文句子，专门验证断点优先级。",
        "第三句继续补充内容，确保段落长度超过字符上限。",
        "第四句用来收尾，确认覆盖完整且没有丢字。",
    ]
    md = "# 中文长段落\n\n" + "".join(sentences)
    chunks = chunk_markdown(md, strategy="chars", max_chars=45, overlap_chars=0)
    assert len(chunks) >= 2
    for chunk in chunks[:-1]:
        # 断点优先落在句末标点，而不是把中文词/短语从中间切开
        assert chunk.text.rstrip().endswith("。"), repr(chunk.text)
    for chunk in chunks:
        assert md[chunk.char_start:chunk.char_end] == chunk.text
    report = check_coverage(chunks, len(md))
    assert report["ok"] is True and report["no_gaps"] is True
    assert "".join(c.text for c in chunks) == md


def test_cjk_heuristic_does_not_split_inside_continuous_han_run():
    md = "# 标题\n\n第一段中文没有标点但是有逗号，后面继续写很多内容，用来检测边界。\n"
    chunks = chunk_markdown(md, strategy="chars", max_chars=20, overlap_chars=0)
    for chunk in chunks[:-1]:
        e = chunk.char_end
        if e < len(md):
            # 两侧都是连续 CJK 汉字时说明切在了中文串中间
            assert not (_is_cjk(md[e - 1]) and _is_cjk(md[e])), repr(md[e - 1:e + 1])
    assert check_coverage(chunks, len(md))["ok"] is True


def test_cjk_overlong_run_without_punctuation_falls_back_to_char_split():
    md = "甲" * 80
    chunks = chunk_markdown(md, strategy="chars", max_chars=25, overlap_chars=0)
    assert len(chunks) > 1
    assert all(len(c.text) <= 25 for c in chunks)
    assert check_coverage(chunks, len(md))["ok"] is True
    assert "".join(c.text for c in chunks) == md


def test_cjk_mixed_english_does_not_break_words():
    md = (
        "# Mixed\n\n"
        "The quick brown fox jumps over the lazy dog near the river bank. "
        "中文段落里混排 English words 以及数字 12345，验证中英混合不破坏英文单词。\n"
    )
    chunks = chunk_markdown(md, strategy="chars", max_chars=40, overlap_chars=0)
    for chunk in chunks[:-1]:
        e = chunk.char_end
        if e < len(md):
            prev_ch, next_ch = md[e - 1], md[e]
            both_ascii_word = (
                prev_ch.isascii() and prev_ch.isalnum()
                and next_ch.isascii() and next_ch.isalnum()
            )
            assert not both_ascii_word, repr(md[e - 5:e + 5])
    assert check_coverage(chunks, len(md))["ok"] is True
    assert "".join(c.text for c in chunks) == md


def test_cjk_token_and_heading_strategies_keep_coverage():
    md = (
        "# 手册\n\n"
        "## 安装\n\n这是一段中文正文，包含多个句子。第二句话用于测试 token 策略。\n\n"
        "## 使用\n\n日常使用说明，同样需要保证覆盖完整。\n"
    )
    for strategy in ("heading", "token"):
        chunks = chunk_markdown(md, strategy=strategy, max_chars=30,
                                max_tokens=20, overlap_chars=0, overlap_tokens=0)
        assert chunks
        assert check_coverage(chunks, len(md))["ok"] is True
        assert "".join(c.text for c in chunks) == md
        for chunk in chunks:
            assert md[chunk.char_start:chunk.char_end] == chunk.text


def test_jieba_tokenizer_available_or_clean_error():
    md = "中文分词边界测试，应该按词切开而不是切断词语。"
    try:
        import jieba  # noqa: F401
    except ImportError:
        with pytest.raises(ValueError, match="jieba"):
            chunk_markdown(md, strategy="chars", max_chars=10,
                           overlap_chars=0, tokenizer="jieba")
        return
    chunks = chunk_markdown(md, strategy="chars", max_chars=10,
                            overlap_chars=0, tokenizer="jieba")
    assert check_coverage(chunks, len(md))["ok"] is True
    assert "".join(c.text for c in chunks) == md


def test_chunk_cli_tokenizer_jieba_reports_missing_dependency(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("中文分词边界测试，应该按词切开。\n", encoding="utf-8")
    try:
        import jieba  # noqa: F401
    except ImportError:
        proc = _run_script(CHUNK_SCRIPT, str(md), "--tokenizer", "jieba")
        assert proc.returncode == 1
        assert "jieba" in proc.stderr
        assert "Traceback" not in proc.stderr
    else:
        proc = _run_script(CHUNK_SCRIPT, str(md), "--tokenizer", "jieba",
                           "--overlap-chars", "0")
        assert proc.returncode == 0, proc.stderr or proc.stdout
        rows = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        assert rows and rows[0]["char_start"] == 0


def test_chunk_cli_accepts_default_heuristic_option(tmp_path):
    md = tmp_path / "cn.md"
    md.write_text("# 中文\n\n第一句。第二句。\n", encoding="utf-8")
    proc = _run_script(CHUNK_SCRIPT, str(md), "--tokenizer", "heuristic",
                       "--max-chars", "10", "--overlap-chars", "0")
    assert proc.returncode == 0, proc.stderr or proc.stdout
    rows = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert rows
    content = md.read_text(encoding="utf-8")
    for row in rows:
        assert row["char_end"] - row["char_start"] == len(row["text"])
        assert content[row["char_start"]:row["char_end"]] == row["text"]


# ---------------------------------------------------------------- normalize

def test_normalize_curly_quotes_and_keep_quotes():
    mod = load_script("normalize_md")
    text = "他说：“你好”，她答：‘世界’。"
    assert mod.normalize_text(text) == '他说："你好"，她答：\'世界\'。\n'
    assert mod.normalize_text(text, keep_quotes=True) == text + "\n"


def test_normalize_fullwidth_alnum_and_punct():
    mod = load_script("normalize_md")
    text = "ＡＢＣ１２３（ｘ）　测试"
    assert mod.normalize_text(text) == "ABC123(x) 测试\n"


def test_normalize_chinese_punctuation_does_not_break_english_or_decimals():
    mod = load_script("normalize_md")
    text = "你好,世界! 版本 3.14 和 time 12:30 ok."
    assert mod.normalize_text(text) == "你好，世界！ 版本 3.14 和 time 12:30 ok.\n"


def test_normalize_zero_width_and_bom():
    mod = load_script("normalize_md")
    text = "\ufeff你\u200b好\u200d世\u2060界\u00ad"
    assert mod.normalize_text(text) == "你好世界\n"


def test_normalize_collapses_blank_lines_and_trailing_whitespace():
    mod = load_script("normalize_md")
    text = "第一行   \n\n\n\n第二行   有   空格\t\n"
    assert mod.normalize_text(text) == "第一行\n\n第二行 有 空格\n"
    keep = mod.normalize_text(text, collapse_blank=False)
    assert "第一行\n\n\n\n第二行" in keep


def test_normalize_cli_only_writes_with_apply_or_output(tmp_path):
    src = tmp_path / "dirty.md"
    original = "“你好” 世界,这是\u200b测试。\n"
    src.write_text(original, encoding="utf-8")

    preview = _run_script(NORMALIZE_SCRIPT, str(src))
    assert preview.returncode == 0, preview.stderr or preview.stdout
    assert "行数" in preview.stdout and "预览" in preview.stdout
    assert src.read_text(encoding="utf-8") == original

    out = tmp_path / "clean.md"
    copied = _run_script(NORMALIZE_SCRIPT, str(src), "-o", str(out))
    assert copied.returncode == 0, copied.stderr or copied.stdout
    assert out.is_file()
    assert out.read_text(encoding="utf-8") == '"你好" 世界，这是测试。\n'
    assert src.read_text(encoding="utf-8") == original

    applied = _run_script(NORMALIZE_SCRIPT, str(src), "--apply")
    assert applied.returncode == 0, applied.stderr or applied.stdout
    assert src.read_text(encoding="utf-8") == '"你好" 世界，这是测试。\n'


def test_normalize_cli_keep_quotes_flag(tmp_path):
    src = tmp_path / "q.md"
    src.write_text("“保持弯引号”\n", encoding="utf-8")
    out = tmp_path / "out.md"
    proc = _run_script(NORMALIZE_SCRIPT, str(src), "--keep-quotes", "-o", str(out))
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert out.read_text(encoding="utf-8") == "“保持弯引号”\n"


def test_normalize_cli_collapse_blank_flag(tmp_path):
    src = tmp_path / "b.md"
    src.write_text("甲\n\n\n\n乙\n", encoding="utf-8")
    out = tmp_path / "out.md"
    proc = _run_script(NORMALIZE_SCRIPT, str(src), "--collapse-blank", "-o", str(out))
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert out.read_text(encoding="utf-8") == "甲\n\n乙\n"


def test_normalize_cli_missing_file_clean_chinese_error(tmp_path):
    proc = _run_script(NORMALIZE_SCRIPT, str(tmp_path / "nope.md"))
    assert proc.returncode == 1
    assert "不存在" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_normalize_subcommand_registered():
    proc = subprocess.run(
        [sys.executable, "-m", "omni_md_toolkit", "normalize", "--help"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=False,
    )
    assert proc.returncode == 0
    assert "--keep-quotes" in proc.stdout and "--collapse-blank" in proc.stdout
