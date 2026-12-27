# -*- coding: utf-8 -*-
"""CSV / TSV -> GFM Markdown 表格。

- 输入 ``.csv`` / ``.tsv`` / ``-``（stdin）；``--delimiter auto|,|\\t|;``
  （auto 用 ``csv.Sniffer``，嗅探失败回退逗号）
- ``--header`` / ``--no-header``（无表头生成 ``列1 列2…``）
- ``--max-rows N`` 截断数据行并加说明
- 单元格转义：``|`` -> ``\\|``、换行 -> ``<br>``、首尾空白用 ``&nbsp;`` 保留
- 编码：utf-8-sig（去 BOM）-> 回退 gbk，失败干净报错
- ``--json`` 输出 ``{header:[], rows:[[...]], total_rows:N}``

用法：

    python scripts/csv_to_md.py <in.csv|tsv|-> [-o out.md] [--delimiter auto] \\
        [--header|--no-header] [--max-rows N] [--json]
"""
import argparse
import csv
import io
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

_EXT_DELIM = {".tsv": "\t"}


def die(msg):
    print("错误：%s" % msg, file=sys.stderr)
    return 1


def decode_bytes(raw):
    """utf-8-sig -> gbk；二进制垃圾（含 NUL）或都解不开时抛 ValueError。"""
    if b"\x00" in raw:
        raise ValueError("输入看起来是二进制文件，不是文本 CSV/TSV")
    for enc in ("utf-8-sig", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法解码文本（已尝试 utf-8 / gbk），请确认文件编码")


def read_raw(path):
    if path == "-":
        return sys.stdin.buffer.read()
    with open(path, "rb") as f:
        return f.read()


def sniff_delimiter(text, path_hint=None, choice="auto"):
    if choice != "auto":
        return choice
    sample = text[:8192]
    if not sample.strip():
        return ","
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        if path_hint and os.path.splitext(path_hint.lower())[1] in _EXT_DELIM:
            return _EXT_DELIM[os.path.splitext(path_hint.lower())[1]]
        return ","


def parse_table(text, delimiter, has_header):
    """返回 (header, rows)；自动补空列、截齐列数。"""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    raw_rows = [row for row in reader]
    # 丢弃纯空行（csv 对文件尾换行可能产出 []）
    raw_rows = [r for r in raw_rows if r]
    if not raw_rows:
        return None, []
    width = max(len(r) for r in raw_rows)
    padded = [r + [""] * (width - len(r)) for r in raw_rows]
    if has_header:
        header = padded[0]
        rows = padded[1:]
    else:
        header = ["列%d" % (i + 1) for i in range(width)]
        rows = padded
    return header, rows


def escape_cell(value):
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    # 保留首尾空白：用 &nbsp; 占位，避免被 Markdown 渲染吞掉
    lead = len(text) - len(text.lstrip(" \t"))
    trail = len(text) - len(text.rstrip(" \t"))
    if lead or trail:
        body = text.strip(" \t")
        text = "&nbsp;" * lead + body + "&nbsp;" * trail
    text = text.replace("|", "\\|").replace("\n", "<br>")
    return text


def render_markdown(header, rows, total_rows, max_rows=None):
    if header is None:
        return ""
    lines = []
    lines.append("| " + " | ".join(escape_cell(c) for c in header) + " |")
    lines.append("| " + " | ".join("---" for _ in header) + " |")
    for row in rows:
        lines.append("| " + " | ".join(escape_cell(c) for c in row) + " |")
    if max_rows is not None and total_rows > len(rows):
        lines.append("")
        lines.append("> 说明：共 %d 行数据，按 --max-rows 截断为前 %d 行。"
                     % (total_rows, len(rows)))
    return "\n".join(lines) + "\n"


def convert(raw, delimiter_choice="auto", has_header=True, max_rows=None, path_hint=None):
    """返回 (markdown, payload)。payload 为 --json 所需结构。"""
    text = decode_bytes(raw)
    delim = sniff_delimiter(text, path_hint, delimiter_choice)
    header, rows = parse_table(text, delim, has_header)
    total_rows = len(rows)
    shown = rows if max_rows is None else rows[:max_rows]
    md = render_markdown(header, shown, total_rows, max_rows)
    payload = {
        "header": header if header is not None else [],
        "rows": shown,
        "total_rows": total_rows,
    }
    return md, payload


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="csv_to_md",
        description="CSV / TSV -> GFM Markdown 表格（纯标准库，仅正向转换）")
    ap.add_argument("input", help="输入 .csv / .tsv 文件；- 表示从 stdin 读取")
    ap.add_argument("-o", "--output", default=None,
                    help="输出 .md（默认同名同目录；stdin 输入默认输出到 stdout）")
    ap.add_argument("--delimiter", default="auto",
                    choices=("auto", ",", "\t", ";"),
                    help="字段分隔符（默认 auto：用 csv.Sniffer 嗅探，失败回退逗号）")
    hdr = ap.add_mutually_exclusive_group()
    hdr.add_argument("--header", dest="header", action="store_true", default=True,
                     help="首行是表头（默认）")
    hdr.add_argument("--no-header", dest="header", action="store_false",
                     help="无表头，自动生成 列1 列2…")
    ap.add_argument("--max-rows", type=int, default=None, metavar="N",
                    help="最多输出 N 行数据（超出截断并加说明）")
    ap.add_argument("--json", action="store_true",
                    help="输出 JSON：{header:[], rows:[[...]], total_rows:N}")
    args = ap.parse_args(argv)

    if args.max_rows is not None and args.max_rows < 0:
        return die("--max-rows 不能为负数")
    if args.input != "-" and not os.path.isfile(args.input):
        return die("文件不存在：%s" % args.input)

    try:
        raw = read_raw(args.input)
    except OSError as e:
        return die("读取失败：%s" % e)

    try:
        md, payload = convert(raw, args.delimiter, args.header, args.max_rows,
                              path_hint=None if args.input == "-" else args.input)
    except ValueError as e:
        return die("转换失败：%s" % e)
    except csv.Error as e:
        return die("CSV 解析失败：%s" % e)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    if args.input == "-" and args.output is None:
        sys.stdout.write(md)
        return 0

    out = args.output or os.path.splitext(args.input)[0] + ".md"
    try:
        with open(out, "w", encoding="utf-8") as f:
            f.write(md)
    except OSError as e:
        return die("写入失败：%s" % e)
    print("已输出：%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
