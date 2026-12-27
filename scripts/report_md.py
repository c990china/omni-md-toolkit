# -*- coding: utf-8 -*-
"""单文件 HTML 报告：把 md_lint / corpus_stats / eval 的结果渲染成一个可离线打开的 HTML。

纯标准库实现（字符串模板 + html.escape），不依赖 jinja2，也不引用任何外部资源。
所有文件名、消息、标题等内容都经过 HTML 转义，防止输入里的 <script> 原样进入页面。

用法：
  python scripts/report_md.py --lint lint.json --stats ./docs --eval eval.json -o report.html
  python scripts/report_md.py --lint ./docs -o report.html --title "语料体检报告"
  python scripts/report_md.py --stats ./docs --no-css -o report.html

输入（可任意组合，至少提供一个）：
  --lint FILE     md_lint 的 --json 输出文件；也可直接传 .md 文件或目录现场体检
  --stats DIR     语料目录，复用 corpus_stats 的统计函数
  --eval FILE     检索评估 JSON（eval --json 的输出：queries / summary / retriever / k）
  -o, --output    输出 HTML 路径（默认 report.html）
  --title TEXT    自定义报告标题
  --no-css        不内联样式，只输出纯结构 HTML

退出码：
  0 成功
  1 输入缺失 / 非法 JSON / 目录为空 / 写入失败
  2 未提供任何输入（用法提示）
"""
import argparse
import html
import importlib.util
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

DEFAULT_OUTPUT = "report.html"
DEFAULT_TITLE = "omni-md-toolkit 报告"

CSS = """
body { font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif;
       margin: 0; padding: 24px; background: #f5f6f8; color: #1f2328; }
h1 { margin: 0 0 20px; font-size: 24px; }
h2 { margin: 28px 0 12px; font-size: 18px; }
.cards { display: flex; gap: 12px; flex-wrap: wrap; margin-bottom: 8px; }
.card { flex: 1 1 160px; background: #fff; border: 1px solid #d0d7de;
        border-radius: 8px; padding: 14px 16px; }
.card .label { font-size: 13px; color: #57606a; }
.card .value { font-size: 26px; font-weight: 600; margin-top: 4px; }
table { border-collapse: collapse; width: 100%; background: #fff;
        border: 1px solid #d0d7de; margin-bottom: 12px; }
th, td { border: 1px solid #d0d7de; padding: 6px 10px; text-align: left;
         vertical-align: top; font-size: 14px; }
th { background: #f0f2f5; }
tr.level-E td { background: #ffe9e9; }
tr.level-W td { background: #fff6e0; }
tr.level-I td { background: #e8f1ff; }
.note { color: #57606a; font-size: 14px; }
@media (prefers-color-scheme: dark) {
  body { background: #0d1117; color: #e6edf3; }
  .card, table { background: #161b22; border-color: #30363d; }
  th { background: #21262d; }
  td, th { border-color: #30363d; }
  tr.level-E td { background: #3b1d1d; }
  tr.level-W td { background: #3a2d12; }
  tr.level-I td { background: #17263d; }
}
""".strip()


def esc(value):
    """统一 HTML 转义（含引号），None 输出空串。"""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _load_script(name):
    """按文件路径加载同目录下的独立脚本（与仓库其它脚本的约定一致）。"""
    path = Path(__file__).resolve().parent / (name + ".py")
    spec = importlib.util.spec_from_file_location("omdt_report_" + name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read_json(path, label):
    p = Path(path)
    if not p.is_file():
        raise ValueError("%s 文件不存在：%s" % (label, path))
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError("%s 读取失败：%s" % (label, exc))
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("%s 不是合法 JSON：%s" % (label, exc))


def load_lint_input(path):
    """加载 md_lint 结果：JSON 文件直接解析，.md/目录则现场调用 md_lint 函数。"""
    p = Path(path)
    if not p.exists():
        raise ValueError("lint 输入不存在：%s" % path)
    if p.is_file() and p.suffix.lower() == ".json":
        data = _read_json(p, "lint")
        if isinstance(data, dict) and isinstance(data.get("reports"), list):
            data = data["reports"]
        if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
            raise ValueError("lint JSON 必须是报告对象数组")
        return data
    targets = [p] if p.is_file() else [p]
    lint = _load_script("md_lint")
    opt = argparse.Namespace(
        recursive=True, source=None, source_ext=None, source_dir=None,
        max_per_rule=3, ignore="", fail_on="error")
    files = lint.collect_targets(str(targets[0]), opt)
    if not files:
        raise ValueError("未找到任何 .md：%s" % path)
    reports = []
    for f in files:
        rep = lint.lint_file(f, opt)
        reports.append({
            "file": rep.path,
            "source": rep.source,
            "error": rep.error,
            "stats": rep.stats,
            "findings": rep.findings,
            "summary": {"E": rep.count("E"), "W": rep.count("W"), "I": rep.count("I")},
        })
    return reports


def load_stats_input(directory):
    """调用 corpus_stats.build_stats 统计目录；空目录按输入错误处理。"""
    root = Path(directory)
    if not root.exists():
        raise ValueError("统计目录不存在：%s" % directory)
    if not root.is_dir():
        raise ValueError("统计输入不是目录：%s" % directory)
    stats_mod = _load_script("corpus_stats")
    data, missing = stats_mod.build_stats(
        str(root), [], recursive=True, include_all=False,
        max_chars=stats_mod.DEFAULT_MAX_CHARS)
    if missing:
        raise ValueError("统计路径不存在：%s" % ", ".join(str(m) for m in missing))
    if not data or not data.get("file_count"):
        raise ValueError("统计目录为空（未找到任何 .md）：%s" % directory)
    return data


def load_eval_input(path):
    """加载 eval --json 输出（queries / summary / retriever / k）。"""
    data = _read_json(path, "eval")
    if not isinstance(data, dict):
        raise ValueError("eval JSON 必须是对象")
    summary = data.get("summary")
    if not isinstance(summary, dict):
        raise ValueError("eval JSON 缺少 summary 对象")
    queries = data.get("queries", [])
    if not isinstance(queries, list) or not all(isinstance(x, dict) for x in queries):
        raise ValueError("eval JSON 的 queries 必须是对象数组")
    return data


# ---------------------------------------------------------------- 渲染

def _flatten_findings(lint_reports):
    rows = []
    for rep in lint_reports:
        fname = rep.get("file", "")
        if rep.get("error"):
            rows.append({
                "file": fname, "rule": "ERROR", "level": "E",
                "line": 0, "message": rep.get("error"),
            })
        for f in rep.get("findings", []):
            if not isinstance(f, dict):
                continue
            code = f.get("code", "")
            level = f.get("level") or (code[:1] if code else "")
            msg = f.get("msg") or ""
            snippet = f.get("snippet") or ""
            if snippet and msg:
                message = "%s（%s）" % (msg, snippet)
            else:
                message = msg or snippet
            rows.append({
                "file": fname,
                "rule": code,
                "level": level,
                "line": f.get("line", 0),
                "message": message,
            })
    return rows


def _render_lint(lint_reports):
    parts = ["<h2>质量问题</h2>"]
    rows = _flatten_findings(lint_reports)
    if not rows:
        parts.append('<p class="note">未发现问题。</p>')
        return "".join(parts), rows
    parts.append(
        "<table><thead><tr><th>文件</th><th>规则</th><th>级别</th>"
        "<th>行号</th><th>消息</th></tr></thead><tbody>")
    for row in rows:
        level = str(row["level"] or "")
        parts.append(
            '<tr class="level-%s"><td>%s</td><td>%s</td><td>%s</td>'
            "<td>%s</td><td>%s</td></tr>" % (
                esc(level), esc(row["file"]), esc(row["rule"]), esc(level),
                esc(row["line"]), esc(row["message"])))
    parts.append("</tbody></table>")
    return "".join(parts), rows


STAT_ROWS = [
    ("file_count", "文件数"),
    ("total_chars", "总字符数"),
    ("total_lines", "总行数"),
    ("avg_chars", "平均单文件字符"),
    ("median_chars", "中位单文件字符"),
    ("max_file_chars", "最大单文件字符"),
    ("code_fences", "代码围栏"),
    ("tables", "表格"),
    ("images", "图片引用"),
    ("links", "链接"),
    ("empty_files", "空文件"),
    ("oversize_files", "超长单文件"),
    ("unfinished_files", "疑似半成品"),
    ("missing_trailing_newline_files", "缺尾换行"),
    ("orphan_heading_files", "孤标题"),
]


def _render_stats(data):
    parts = ["<h2>语料统计</h2>"]
    rows = []
    for key, label in STAT_ROWS:
        if key in data:
            rows.append((label, data[key]))
    headings = data.get("headings")
    if isinstance(headings, dict):
        for h in ("h1", "h2", "h3", "h4", "h5", "h6"):
            if h in headings:
                rows.append(("标题 " + h, headings[h]))
    lang = data.get("language")
    if isinstance(lang, dict):
        if "cjk_ratio" in lang:
            rows.append(("中文占比", "%.2f%%" % (float(lang["cjk_ratio"]) * 100)))
        if "latin_ratio" in lang:
            rows.append(("英文占比", "%.2f%%" % (float(lang["latin_ratio"]) * 100)))
        if "guessed" in lang:
            rows.append(("语言猜测", lang["guessed"]))
    parts.append("<table><thead><tr><th>指标</th><th>数值</th></tr></thead><tbody>")
    for label, value in rows:
        parts.append("<tr><td>%s</td><td>%s</td></tr>" % (esc(label), esc(value)))
    parts.append("</tbody></table>")

    files = data.get("files")
    if isinstance(files, list) and files:
        parts.append("<h2>逐文件明细</h2>")
        parts.append(
            "<table><thead><tr><th>路径</th><th>字符</th><th>行数</th>"
            "<th>标题</th><th>代码围栏</th><th>表格</th><th>图片</th><th>链接</th>"
            "</tr></thead><tbody>")
        for rec in files:
            if not isinstance(rec, dict):
                continue
            titles = sum(int(rec.get("h%d" % i, 0) or 0) for i in range(1, 7))
            parts.append(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                "<td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                    esc(rec.get("path", "")), esc(rec.get("chars", 0)),
                    esc(rec.get("lines", 0)), esc(titles),
                    esc(rec.get("code_fences", 0)), esc(rec.get("tables", 0)),
                    esc(rec.get("images", 0)), esc(rec.get("links", 0))))
        parts.append("</tbody></table>")
    return "".join(parts)


EVAL_METRICS = ("hit@k", "recall@k", "mrr", "ndcg@k")


def _fmt_metric(value):
    try:
        return "%.4f" % float(value)
    except (TypeError, ValueError):
        return str(value)


def _render_eval(data):
    parts = ["<h2>检索评估</h2>"]
    meta = []
    if data.get("retriever"):
        meta.append("检索器：%s" % esc(data["retriever"]))
    if data.get("k") is not None:
        meta.append("k：%s" % esc(data["k"]))
    if meta:
        parts.append('<p class="note">%s</p>' % "　".join(meta))
    summary = data.get("summary", {})
    parts.append("<table><thead><tr><th>指标</th><th>汇总值</th></tr></thead><tbody>")
    for key in EVAL_METRICS:
        if key in summary:
            parts.append("<tr><td>%s</td><td>%s</td></tr>" % (
                esc(key), esc(_fmt_metric(summary[key]))))
    for key in summary:
        if key not in EVAL_METRICS:
            parts.append("<tr><td>%s</td><td>%s</td></tr>" % (
                esc(key), esc(summary[key])))
    parts.append("</tbody></table>")

    queries = data.get("queries", [])
    if queries:
        parts.append(
            "<table><thead><tr><th>查询</th><th>hit@k</th><th>recall@k</th>"
            "<th>mrr</th><th>ndcg@k</th></tr></thead><tbody>")
        for row in queries:
            parts.append(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                    esc(row.get("query", "")),
                    esc(_fmt_metric(row.get("hit@k", 0))),
                    esc(_fmt_metric(row.get("recall@k", 0))),
                    esc(_fmt_metric(row.get("mrr", 0))),
                    esc(_fmt_metric(row.get("ndcg@k", 0)))))
        parts.append("</tbody></table>")
    return "".join(parts)


def render_html(title, lint_reports=None, stats_data=None, eval_data=None, no_css=False):
    """把各来源结果渲染为完整 HTML 字符串。所有动态内容均 HTML 转义。"""
    parts = ["<!DOCTYPE html>", '<html lang="zh-CN">', "<head>",
             '<meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             "<title>%s</title>" % esc(title)]
    if not no_css:
        parts.append("<style>%s</style>" % CSS)
    parts.append("</head><body>")
    parts.append("<h1>%s</h1>" % esc(title))

    lint_rows = _flatten_findings(lint_reports) if lint_reports is not None else []
    problem_value = str(len(lint_rows)) if lint_reports is not None else "—"
    if stats_data is not None:
        file_value = stats_data.get("file_count", "—")
        char_value = stats_data.get("total_chars", "—")
    elif lint_reports is not None:
        file_value = len(lint_reports)
        char_value = "—"
    else:
        file_value = "—"
        char_value = "—"

    parts.append('<div class="cards">')
    for label, value in (("问题数", problem_value), ("文件数", file_value),
                         ("字符数", char_value)):
        parts.append(
            '<div class="card"><div class="label">%s</div>'
            '<div class="value">%s</div></div>' % (esc(label), esc(value)))
    parts.append("</div>")

    if lint_reports is not None:
        section, _ = _render_lint(lint_reports)
        parts.append(section)
    else:
        parts.append('<h2>质量问题</h2>'
                     '<p class="note">未提供 lint 结果（--lint），已跳过。</p>')

    if stats_data is not None:
        parts.append(_render_stats(stats_data))
    else:
        parts.append('<h2>语料统计</h2>'
                     '<p class="note">未提供统计目录（--stats），已跳过。</p>')

    if eval_data is not None:
        parts.append(_render_eval(eval_data))
    else:
        parts.append('<h2>检索评估</h2>'
                     '<p class="note">未提供评估结果（--eval），已跳过。</p>')

    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------- 入口

def build_parser():
    ap = argparse.ArgumentParser(
        description="把 md_lint / corpus_stats / eval 结果渲染为单文件离线 HTML 报告")
    ap.add_argument("--lint", default=None, metavar="FILE",
                    help="md_lint 的 --json 输出文件；也可直接传 .md 文件或目录")
    ap.add_argument("--stats", default=None, metavar="DIR",
                    help="语料目录（复用 corpus_stats 统计）")
    ap.add_argument("--eval", default=None, metavar="FILE",
                    help="检索评估 JSON（eval --json 输出）")
    ap.add_argument("-o", "--output", default=DEFAULT_OUTPUT, metavar="FILE",
                    help="输出 HTML 路径（默认 %s）" % DEFAULT_OUTPUT)
    ap.add_argument("--title", default=DEFAULT_TITLE, help="报告标题")
    ap.add_argument("--no-css", action="store_true", help="不内联样式，只输出纯结构")
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    if not args.lint and not args.stats and not args.eval:
        ap.error("至少需要 --lint / --stats / --eval 之一作为输入")

    lint_reports = None
    stats_data = None
    eval_data = None
    try:
        if args.lint:
            lint_reports = load_lint_input(args.lint)
        if args.stats:
            stats_data = load_stats_input(args.stats)
        if args.eval:
            eval_data = load_eval_input(args.eval)
    except (ValueError, OSError) as exc:
        sys.stderr.write("[错误] %s\n" % exc)
        return 1

    out_path = Path(args.output)
    if out_path.exists() and out_path.is_dir():
        sys.stderr.write("[错误] 输出路径是目录：%s\n" % args.output)
        return 1

    page = render_html(
        args.title, lint_reports=lint_reports, stats_data=stats_data,
        eval_data=eval_data, no_css=args.no_css)
    try:
        if out_path.parent and not out_path.parent.exists():
            out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(page, encoding="utf-8")
    except OSError as exc:
        sys.stderr.write("[错误] 写入报告失败：%s\n" % exc)
        return 1

    print("[已生成] HTML 报告：%s" % args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
