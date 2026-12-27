# -*- coding: utf-8 -*-
"""HTML 报告脚本（report_md）测试：XSS 转义、输入组合、边界报错与退出码。"""
import json
import subprocess
import sys
from pathlib import Path

from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "report_md.py"


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def sample_lint():
    return [{
        "file": "docs/a.md",
        "source": None,
        "error": None,
        "stats": {"lines": 3, "tables": 0, "images": 0, "headings": 1},
        "findings": [
            {"code": "W-ENC-03", "level": "W", "line": 2,
             "snippet": "x ", "msg": "行尾有多余空白"},
            {"code": "E-STR-01", "level": "E", "line": 0,
             "snippet": "<全文>", "msg": "缺少一级标题（H1）"},
        ],
        "summary": {"E": 1, "W": 1, "I": 0},
    }]


def sample_eval():
    return {
        "queries": [{"query": "检索 评估", "relevant": ["a.md"],
                     "retrieved": ["a.md"], "hit@k": 1.0,
                     "recall@k": 1.0, "mrr": 1.0, "ndcg@k": 1.0}],
        "summary": {"hit@k": 1.0, "recall@k": 1.0, "mrr": 1.0, "ndcg@k": 1.0},
        "retriever": "lexical",
        "k": 5,
    }


# ---------------------------------------------------------------- XSS 转义

def test_render_escapes_xss_in_every_section():
    mod = load_script("report_md")
    payload = '<script>alert("xss")</script>'
    lint = [{
        "file": payload + ".md",
        "error": payload,
        "findings": [{"code": "W-PAR-01", "level": "W", "line": 1,
                      "snippet": "<img src=x onerror=alert(1)>", "msg": payload}],
    }]
    stats = {
        "file_count": 1, "total_chars": 10, "total_lines": 1,
        "files": [{"path": payload + ".md", "chars": 10, "lines": 1}],
    }
    ev = sample_eval()
    ev["queries"][0]["query"] = payload
    ev["retriever"] = payload

    page = mod.render_html(payload, lint_reports=lint, stats_data=stats, eval_data=ev)

    assert "<script>alert" not in page
    assert "<img src=x onerror=" not in page
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;.md" in page


# ---------------------------------------------------------------- 输入组合

def test_cli_combines_lint_stats_eval(tmp_path, capsys):
    mod = load_script("report_md")
    lint_json = write_json(tmp_path / "lint.json", sample_lint())
    eval_json = write_json(tmp_path / "eval.json", sample_eval())
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("# 标题\n\n正文内容。\n", encoding="utf-8")
    (docs / "b.md").write_text("# 另一个\n\n内容。\n", encoding="utf-8")
    out = tmp_path / "report.html"

    rc = mod.main(["--lint", str(lint_json), "--stats", str(docs),
                   "--eval", str(eval_json), "-o", str(out), "--title", "体检报告"])

    assert rc == 0
    page = out.read_text(encoding="utf-8")
    assert "体检报告" in page
    assert "<h2>质量问题</h2>" in page and "W-ENC-03" in page and "E-STR-01" in page
    assert "<h2>语料统计</h2>" in page and "<h2>检索评估</h2>" in page
    assert "lexical" in page and "检索 评估" in page
    assert "未提供" not in page
    assert "已生成" in capsys.readouterr().out


def test_cli_lint_only_accepts_markdown_and_notes_skipped(tmp_path):
    mod = load_script("report_md")
    md = tmp_path / "bad.md"
    md.write_text("正文没有标题。\n", encoding="utf-8")
    out = tmp_path / "lint_only.html"

    rc = mod.main(["--lint", str(md), "-o", str(out)])
    assert rc == 0
    page = out.read_text(encoding="utf-8")
    assert "E-STR-01" in page
    assert "未提供统计目录" in page and "未提供评估结果" in page


def test_cli_stats_only_no_css(tmp_path):
    mod = load_script("report_md")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("# 标题\n\n正文。\n", encoding="utf-8")
    out = tmp_path / "plain.html"

    rc = mod.main(["--stats", str(docs), "-o", str(out), "--no-css"])
    assert rc == 0
    page = out.read_text(encoding="utf-8")
    assert "<style>" not in page
    assert "<h2>语料统计</h2>" in page and "<h2>质量问题</h2>" in page
    assert "未提供 lint 结果" in page and "未提供评估结果" in page


def test_cli_eval_only(tmp_path):
    mod = load_script("report_md")
    eval_json = write_json(tmp_path / "eval.json", sample_eval())
    out = tmp_path / "eval.html"

    rc = mod.main(["--eval", str(eval_json), "-o", str(out)])
    assert rc == 0
    page = out.read_text(encoding="utf-8")
    assert "<h2>检索评估</h2>" in page and "hit@k" in page
    assert "未提供 lint 结果" in page and "未提供统计目录" in page


# ---------------------------------------------------------------- 边界报错与退出码

def test_no_arguments_exits_2_with_usage(tmp_path):
    rc = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True,
                        cwd=str(tmp_path), check=False)
    err = rc.stderr.decode("utf-8", "replace")
    assert rc.returncode == 2
    assert "至少需要" in err and "usage" in err.lower()
    assert not (tmp_path / "report.html").exists()


def test_missing_lint_json_clean_error(tmp_path, capsys):
    mod = load_script("report_md")
    rc = mod.main(["--lint", str(tmp_path / "missing.json"), "-o", str(tmp_path / "r.html")])
    err = capsys.readouterr().err
    assert rc == 1
    assert "不存在" in err and "Traceback" not in err


def test_invalid_json_clean_error(tmp_path, capsys):
    mod = load_script("report_md")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    rc = mod.main(["--lint", str(bad), "-o", str(tmp_path / "r.html")])
    err = capsys.readouterr().err
    assert rc == 1
    assert "不是合法 JSON" in err and "Traceback" not in err


def test_eval_wrong_shape_clean_error(tmp_path, capsys):
    mod = load_script("report_md")
    bad = write_json(tmp_path / "eval.json", {"queries": []})
    rc = mod.main(["--eval", str(bad), "-o", str(tmp_path / "r.html")])
    err = capsys.readouterr().err
    assert rc == 1
    assert "summary" in err and "Traceback" not in err


def test_empty_stats_dir_clean_error(tmp_path, capsys):
    mod = load_script("report_md")
    empty = tmp_path / "empty"
    empty.mkdir()
    rc = mod.main(["--stats", str(empty), "-o", str(tmp_path / "r.html")])
    err = capsys.readouterr().err
    assert rc == 1
    assert "为空" in err and "Traceback" not in err


def test_missing_stats_dir_clean_error(tmp_path, capsys):
    mod = load_script("report_md")
    rc = mod.main(["--stats", str(tmp_path / "nope"), "-o", str(tmp_path / "r.html")])
    err = capsys.readouterr().err
    assert rc == 1
    assert "不存在" in err and "Traceback" not in err


def test_output_path_is_directory_clean_error(tmp_path, capsys):
    mod = load_script("report_md")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("# 标题\n\n正文。\n", encoding="utf-8")
    rc = mod.main(["--stats", str(docs), "-o", str(tmp_path)])
    err = capsys.readouterr().err
    assert rc == 1
    assert "目录" in err and "Traceback" not in err


def test_output_parent_dirs_created(tmp_path):
    mod = load_script("report_md")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("# 标题\n\n正文。\n", encoding="utf-8")
    out = tmp_path / "nested" / "dir" / "report.html"
    rc = mod.main(["--stats", str(docs), "-o", str(out)])
    assert rc == 0
    assert out.is_file()
    assert "<!DOCTYPE html>" in out.read_text(encoding="utf-8")
