"""新增输入格式脚本测试：eml / subtitle / ipynb / structured。"""
import base64
import json
import sys
from email.message import EmailMessage

import pytest

from conftest import load_script


def run_main(name, argv):
    mod = load_script(name)
    return mod.main(list(argv))


# ---------------------------------------------------------------- EML

def make_eml(path, html_only=False):
    msg = EmailMessage()
    msg["From"] = "Alice <alice@example.com>"
    msg["To"] = "Bob <bob@example.com>"
    msg["Cc"] = "carol@example.com"
    msg["Date"] = "Mon, 1 Jan 2024 10:00:00 +0800"
    msg["Subject"] = "季度报告"
    if html_only:
        msg.set_content("<h1>报告</h1><p>正文<strong>加粗</strong></p>", subtype="html")
    else:
        msg.set_content("第一段中文正文。\n\n第二段。")
    msg.add_attachment(b"hello attachment", maintype="application", subtype="octet-stream",
                       filename="data.bin")
    path.write_bytes(msg.as_bytes())
    return path


def test_eml_headers_body_and_attachment_list(tmp_path, capsys):
    src = make_eml(tmp_path / "mail.eml")
    out = tmp_path / "mail.md"
    rc = run_main("eml_to_md", [str(src), "-o", str(out)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "# 季度报告" in md
    assert "**发件人**" in md and "alice@example.com" in md
    assert "**收件人**" in md and "bob@example.com" in md
    assert "**抄送**" in md and "carol@example.com" in md
    assert "**日期**" in md
    assert "第一段中文正文。" in md
    assert "## 附件" in md
    assert "data.bin" in md and "application/octet-stream" in md and "16 B" in md
    # 默认不落盘二进制
    assert not (tmp_path / "data.bin").exists()


def test_eml_html_fallback_and_save_attachments(tmp_path):
    src = make_eml(tmp_path / "html.eml", html_only=True)
    out = tmp_path / "html.md"
    att_dir = tmp_path / "att"
    rc = run_main("eml_to_md", [str(src), "-o", str(out), "--save-attachments", str(att_dir)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "# 报告" in md
    assert "**加粗**" in md
    saved = att_dir / "data.bin"
    assert saved.exists() and saved.read_bytes() == b"hello attachment"


def test_eml_missing_file_exits_1(tmp_path, capsys):
    rc = run_main("eml_to_md", [str(tmp_path / "nope.eml")])
    assert rc == 1
    err = capsys.readouterr().err
    assert "文件不存在" in err and "Traceback" not in err


# ---------------------------------------------------------------- 字幕

SRT_TEXT = """1
00:00:01,000 --> 00:00:03,000
<i>你好</i>，世界

2
00:00:03,500 --> 00:00:05,000
第二句
第二句

3
00:00:20,000 --> 00:00:22,000
间隔很远的一句
"""

VTT_TEXT = """WEBVTT

NOTE this is a comment

cue-1
00:00:01.000 --> 00:00:04.000 align:start
<v Speaker>第一行</v>
<font color="red">样式</font>第二行

00:00:05.000 --> 00:00:07.000
Another line
"""


def test_srt_timestamp_list_and_cleanup(tmp_path):
    src = tmp_path / "a.srt"
    src.write_text(SRT_TEXT, encoding="utf-8")
    out = tmp_path / "a.md"
    rc = run_main("subtitle_to_md", [str(src), "-o", str(out)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "- `[00:00:01.000 - 00:00:03.000]` 你好，世界" in md
    # 去 HTML 标签、去相邻重复行
    assert "<i>" not in md and "第二句 第二句" not in md
    assert "第二句" in md
    assert "00:00:20.000" in md


def test_srt_merge_gap_merges_close_cues(tmp_path):
    src = tmp_path / "a.srt"
    src.write_text(SRT_TEXT, encoding="utf-8")
    out = tmp_path / "merged.md"
    rc = run_main("subtitle_to_md", [str(src), "-o", str(out), "--merge-gap", "1.5"])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    # 第 1、2 条间隔 0.5s < 1.5 → 合并；第 3 条间隔 15s → 独立段落
    paragraphs = [p for p in md.strip().split("\n\n") if p.strip()]
    assert len(paragraphs) == 2
    assert "你好" in paragraphs[0] and "第二句" in paragraphs[0]
    assert "间隔很远的一句" in paragraphs[1]
    assert "00:00:01" not in md


def test_vtt_parsing_and_note_skipped(tmp_path):
    src = tmp_path / "b.vtt"
    src.write_text(VTT_TEXT, encoding="utf-8")
    out = tmp_path / "b.md"
    rc = run_main("subtitle_to_md", [str(src), "-o", str(out)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "第一行" in md and "第二行" in md
    assert "Another line" in md
    assert "this is a comment" not in md
    assert "<v" not in md and "<font" not in md


def test_subtitle_broken_input_exits_1(tmp_path, capsys):
    src = tmp_path / "bad.srt"
    src.write_text("这不是字幕文件\n随便写点东西\n", encoding="utf-8")
    rc = run_main("subtitle_to_md", [str(src)])
    assert rc == 1
    err = capsys.readouterr().err
    assert "未解析到任何字幕" in err and "Traceback" not in err


# ---------------------------------------------------------------- IPYNB

def make_nb(path):
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"language": "python"}},
        "cells": [
            {"cell_type": "markdown", "metadata": {}, "source": ["# 标题\n", "说明文字"]},
            {"cell_type": "code", "metadata": {}, "execution_count": 1,
             "source": ["print('hi')\n", "x = 1"],
             "outputs": [
                 {"output_type": "stream", "name": "stdout", "text": ["hi\n"]},
                 {"output_type": "display_data", "data": {
                     "image/png": base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode(),
                     "text/plain": ["<Figure>"]}},
             ]},
            {"cell_type": "code", "metadata": {}, "execution_count": 2,
             "source": "very_long = 1", "outputs": [
                 {"output_type": "stream", "name": "stdout", "text": "x" * 5000}]},
        ],
    }
    path.write_text(json.dumps(nb, ensure_ascii=False), encoding="utf-8")
    return path


def test_ipynb_markdown_and_code_cells(tmp_path):
    src = make_nb(tmp_path / "nb.ipynb")
    out = tmp_path / "nb.md"
    rc = run_main("ipynb_to_md", [str(src), "-o", str(out)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "# 标题" in md and "说明文字" in md
    assert "```python" in md
    assert "print('hi')" in md and "x = 1" in md
    assert "```text" not in md          # 默认不带输出


def test_ipynb_with_outputs_truncates(tmp_path):
    src = make_nb(tmp_path / "nb.ipynb")
    out = tmp_path / "nb_out.md"
    rc = run_main("ipynb_to_md", [str(src), "-o", str(out), "--with-outputs"])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "```text" in md
    assert "hi" in md
    assert "输出过长，已截断" in md
    assert "x" * 2001 not in md


def test_ipynb_extract_images(tmp_path):
    src = make_nb(tmp_path / "nb.ipynb")
    out = tmp_path / "nb_img.md"
    img_dir = tmp_path / "imgs"
    rc = run_main("ipynb_to_md", [str(src), "-o", str(out), "--extract-images", str(img_dir)])
    assert rc == 0
    pngs = list(img_dir.glob("*.png"))
    assert len(pngs) == 1
    assert pngs[0].read_bytes() == b"\x89PNG\r\n\x1a\nfake"
    md = out.read_text(encoding="utf-8")
    assert "![输出图像" in md and "imgs/" in md


def test_ipynb_broken_json_exits_1(tmp_path, capsys):
    src = tmp_path / "bad.ipynb"
    src.write_text("{not json", encoding="utf-8")
    rc = run_main("ipynb_to_md", [str(src)])
    assert rc == 1
    err = capsys.readouterr().err
    assert "JSON 解析失败" in err and "Traceback" not in err


# ---------------------------------------------------------------- 结构化

def test_json_array_to_table_with_union_columns(tmp_path):
    src = tmp_path / "rows.json"
    data = [{"name": "Alice", "age": 30}, {"name": "Bob", "city": "上海"}]
    src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "rows.md"
    rc = run_main("structured_to_md", [str(src), "-o", str(out)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "| name | age | city |" in md
    assert "| --- | --- | --- |" in md
    assert "| Alice | 30 |  |" in md
    assert "| Bob |  | 上海 |" in md


def test_json_object_to_key_value_and_nested(tmp_path):
    src = tmp_path / "obj.json"
    data = {"title": "配置", "db": {"host": "localhost", "port": 5432}, "tags": ["a", "b"]}
    src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "obj.md"
    rc = run_main("structured_to_md", [str(src), "-o", str(out)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "- **title**：配置" in md
    assert "## db" in md and "- **host**：localhost" in md
    assert "- **tags**：" in md and "  - a" in md and "  - b" in md


def test_xml_nested_headings(tmp_path):
    src = tmp_path / "doc.xml"
    src.write_text('<book id="1"><title>书名</title><chapter><name>第一章</name>'
                   '<para>正文内容</para></chapter></book>', encoding="utf-8")
    out = tmp_path / "doc.md"
    rc = run_main("structured_to_md", [str(src), "-o", str(out)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "# book" in md and "- **id**：1" in md
    assert "## title" in md and "书名" in md
    assert "## chapter" in md and "### name" in md and "第一章" in md
    assert "### para" in md and "正文内容" in md


def test_structured_broken_inputs_exit_1(tmp_path, capsys):
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{oops", encoding="utf-8")
    assert run_main("structured_to_md", [str(bad_json)]) == 1
    bad_xml = tmp_path / "bad.xml"
    bad_xml.write_text("<root><unclosed>", encoding="utf-8")
    assert run_main("structured_to_md", [str(bad_xml)]) == 1
    err = capsys.readouterr().err
    assert "XML 解析失败" in err and "Traceback" not in err


def test_yaml_missing_pyyaml_clean_error(tmp_path, capsys, monkeypatch):
    src = tmp_path / "a.yaml"
    src.write_text("a: 1\n", encoding="utf-8")
    monkeypatch.setitem(sys.modules, "yaml", None)
    rc = run_main("structured_to_md", [str(src)])
    assert rc == 1
    err = capsys.readouterr().err
    assert "pip install pyyaml" in err and "Traceback" not in err


def test_yaml_supported_when_pyyaml_present(tmp_path):
    pytest.importorskip("yaml")
    src = tmp_path / "a.yaml"
    src.write_text("name: 测试\nitems:\n  - a\n  - b\n", encoding="utf-8")
    out = tmp_path / "a.md"
    rc = run_main("structured_to_md", [str(src), "-o", str(out)])
    assert rc == 0
    md = out.read_text(encoding="utf-8")
    assert "- **name**：测试" in md
    assert "  - a" in md and "  - b" in md
