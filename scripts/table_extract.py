# -*- coding: utf-8 -*-
"""从 Markdown 中抽取 GFM 表格，输出结构化 JSON 或 CSV（纯标准库）。

特性：
  - 忽略围栏代码块（``` / ~~~）里的伪表格
  - 处理单元格内转义管道 ``\\|``（不会被当成列分隔）
  - 识别对齐行（``:---`` / ``:---:`` / ``---:``），JSON 中附带 align
  - 多表 / 单表筛选、--index N（1 起始）、--min-rows N 过滤过短表
  - --json 输出数组（每表含 headers / align / rows / index）
  - --csv 每表一个 CSV，--merge 合并输出

用法：
  python scripts/table_extract.py "a.md" --json
  python scripts/table_extract.py "a.md" --csv -o out_dir/
  python scripts/table_extract.py "a.md" --csv --merge -o all.csv
  python scripts/table_extract.py "a.md" --index 2 --min-rows 3
"""
import argparse
import csv
import io
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_DELIM_CELL_RE = re.compile(r"^:?-+:?$")


# ---------------------------------------------------------------- 解析

def split_row(line):
    """把一行拆成单元格列表；不是表格行（无管道）返回 None。

    支持转义管道 ``\\|``（还原为字面量 ``|``），行首/行尾的外层管道可有可无。
    """
    s = line.strip()
    if not s or "|" not in s:
        return None
    cells = []
    cur = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n and s[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if ch == "|":
            cells.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    if s.startswith("|") and cells and cells[0] == "":
        cells.pop(0)
    if s.endswith("|") and cells and cells[-1] == "":
        cells.pop()
    return cells


def is_delimiter_row(cells):
    """是否为 GFM 对齐行（每格形如 ``---`` / ``:---`` / ``---:`` / ``:---:``）。"""
    return bool(cells) and all(_DELIM_CELL_RE.match(c) for c in cells)


def parse_alignment(cells):
    out = []
    for c in cells:
        left = c.startswith(":")
        right = c.endswith(":")
        if left and right:
            out.append("center")
        elif left:
            out.append("left")
        elif right:
            out.append("right")
        else:
            out.append(None)
    return out


def parse_tables(text):
    """扫描全文，返回表格列表：[{index, headers, align, rows}]。"""
    lines = text.splitlines()
    tables = []
    i = 0
    n = len(lines)
    fence = None
    while i < n:
        line = lines[i]
        m = _FENCE_RE.match(line)
        if m:
            marker = m.group(1)[0]
            if fence is None:
                fence = marker
            elif fence == marker:
                fence = None
            i += 1
            continue
        if fence is not None:
            i += 1
            continue

        header = split_row(line)
        if header is None or is_delimiter_row(header):
            i += 1
            continue
        if i + 1 >= n:
            i += 1
            continue
        delim = split_row(lines[i + 1])
        if delim is None or not is_delimiter_row(delim):
            i += 1
            continue
        if len(delim) != len(header):
            i += 1
            continue

        ncol = len(header)
        rows = []
        j = i + 2
        while j < n:
            cells = split_row(lines[j])
            if cells is None or is_delimiter_row(cells):
                break
            if len(cells) < ncol:
                cells = cells + [""] * (ncol - len(cells))
            elif len(cells) > ncol:
                cells = cells[:ncol]
            rows.append(cells)
            j += 1
        tables.append({
            "index": len(tables) + 1,
            "headers": header,
            "align": parse_alignment(delim),
            "rows": rows,
        })
        i = j
    return tables


# ---------------------------------------------------------------- 输出

def _csv_text(table):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(table["headers"])
    for row in table["rows"]:
        writer.writerow(row)
    return buf.getvalue()


def _filter_tables(tables, index, min_rows):
    if index is not None:
        picked = [t for t in tables if t["index"] == index]
        if not picked:
            return []
        tables = picked
    if min_rows is not None:
        tables = [t for t in tables if len(t["rows"]) >= min_rows]
    return tables


def _write_csv(tables, out_path, merge):
    if not tables:
        return
    if merge or len(tables) == 1:
        text = "\n".join(_csv_text(t) for t in tables)
        if out_path:
            parent = os.path.dirname(os.path.abspath(out_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(out_path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
        else:
            sys.stdout.write(text)
        return
    # 多表、不合并
    if out_path:
        if os.path.isfile(out_path):
            with open(out_path, "w", encoding="utf-8", newline="") as f:
                f.write("\n".join(_csv_text(t) for t in tables))
            return
        os.makedirs(out_path, exist_ok=True)
        for t in tables:
            p = os.path.join(out_path, "table_%d.csv" % t["index"])
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(_csv_text(t))
        return
    sys.stdout.write("\n".join(_csv_text(t) for t in tables))


def main():
    ap = argparse.ArgumentParser(description="从 Markdown 抽取 GFM 表格（JSON / CSV）")
    ap.add_argument("path", help="输入 .md 文件")
    ap.add_argument("--json", action="store_true", help="输出 JSON（默认）")
    ap.add_argument("--csv", action="store_true", help="输出 CSV")
    ap.add_argument("--merge", action="store_true", help="--csv 时合并所有表到同一输出")
    ap.add_argument("-o", "--output", default="", help="输出文件；多表 CSV 时作为目录")
    ap.add_argument("--index", type=int, default=None, help="只抽第 N 个表（1 起始）")
    ap.add_argument("--min-rows", type=int, default=0, help="只保留数据行数 >= N 的表")
    a = ap.parse_args()

    if not os.path.isfile(a.path):
        sys.stderr.write("[错误] 找不到文件：%s\n" % a.path)
        return 1
    try:
        raw = open(a.path, encoding="utf-8-sig").read()
    except Exception as e:  # noqa: BLE001
        sys.stderr.write("[错误] 读取失败：%s\n" % e)
        return 1

    tables = parse_tables(raw)
    if a.index is not None and (a.index < 1 or a.index > len(tables)):
        sys.stderr.write("[错误] --index %d 超出范围（共 %d 个表）\n" % (a.index, len(tables)))
        return 1
    tables = _filter_tables(tables, a.index, a.min_rows if a.min_rows > 0 else None)

    if a.csv:
        _write_csv(tables, a.output, a.merge)
        return 0

    payload = json.dumps(tables, ensure_ascii=False, indent=2)
    if a.output:
        parent = os.path.dirname(os.path.abspath(a.output))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(a.output, "w", encoding="utf-8") as f:
            f.write(payload + "\n")
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
