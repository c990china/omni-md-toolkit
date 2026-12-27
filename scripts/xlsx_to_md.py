# -*- coding: utf-8 -*-
"""XLSX -> Markdown：纯标准库读取 OOXML（zipfile + xml.etree），不依赖 openpyxl / pandas。

特点：
  - 每个工作表输出 `## <sheet 名>` + GFM 表格。
  - 支持共享字符串、内联字符串、数字/日期（按 numberFormat 粗判日期，--raw-numbers 保留原值）、
    布尔、公式缓存值、空单元格占位、列数对齐。
  - 合并单元格默认只保留左上角首值、其余置空；--merge-fill 把首值填满整个合并区。
  - 跳过隐藏表（--include-hidden 打开）与完全空行。
  - --sheet 只导指定表；--max-rows 截断数据行并加省略说明；--json 输出结构化 sheets → rows。

用法：
  python xlsx_to_md.py "book.xlsx"                 # 输出同名 book.md
  python xlsx_to_md.py "book.xlsx" -o out.md --sheet "Sheet1" --max-rows 50
  python xlsx_to_md.py "book.xlsx" --json          # 结构化 JSON 打到标准输出
"""
import argparse
import datetime as _dt
import json
import posixpath
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

_BUILTIN_DATE_FMTS = set(range(14, 23)) | {45, 46, 47}
_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")
_MERGE_REF_RE = re.compile(r"^([A-Za-z]+)(\d+):([A-Za-z]+)(\d+)$")


def _local(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_child(elem, name):
    for ch in elem:
        if _local(ch.tag) == name:
            return ch
    return None


def _find_all(elem, name):
    return [ch for ch in elem if _local(ch.tag) == name]


def _attr_local(elem, name):
    for k, v in elem.attrib.items():
        if _local(k) == name:
            return v
    return None


def _col_to_index(letters):
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _read_rels(zf, rels_path):
    """读取 xl/_rels/workbook.xml.rels，返回 rId -> zip 内路径。"""
    try:
        data = zf.read(rels_path)
    except KeyError:
        return {}
    root = ET.fromstring(data)
    out = {}
    for rel in root:
        if _local(rel.tag) != "Relationship":
            continue
        rid = rel.get("Id")
        target = rel.get("Target") or ""
        if not rid or not target:
            continue
        if target.startswith("/"):
            path = target.lstrip("/")
        else:
            path = posixpath.normpath(posixpath.join("xl", target))
        out[rid] = path
    return out


def _read_workbook(zf):
    """返回 (sheets, date1904)。sheets: [{name, rid, thread_path, hidden}]。"""
    try:
        data = zf.read("xl/workbook.xml")
    except KeyError:
        raise ValueError("不是有效的 xlsx：缺少 xl/workbook.xml")
    root = ET.fromstring(data)
    date1904 = False
    for pr in root.iter():
        if _local(pr.tag) == "workbookPr":
            v = (pr.get("date1904") or "").lower()
            date1904 = v in ("1", "true")
            break
    rels = _read_rels(zf, "xl/_rels/workbook.xml.rels")
    sheets = []
    for elem in root.iter():
        if _local(elem.tag) != "sheet":
            continue
        name = elem.get("name") or ""
        rid = _attr_local(elem, "id")
        state = (elem.get("state") or "").lower()
        hidden = state in ("hidden", "veryhidden")
        path = rels.get(rid) if rid else None
        sheets.append({
            "name": name,
            "hidden": hidden,
            "path": path,
        })
    return sheets, date1904


def _read_shared_strings(zf):
    try:
        data = zf.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(data)
    strings = []
    for si in root:
        if _local(si.tag) != "si":
            continue
        parts = []
        for node in si.iter():
            if _local(node.tag) == "t":
                parts.append(node.text or "")
        strings.append("".join(parts))
    return strings


def _format_code_is_date(fmt):
    clean = re.sub(r'"[^"]*"', "", fmt)
    clean = re.sub(r"\[[^\]]*\]", "", clean)
    clean = re.sub(r"\\.", "", clean)
    low = clean.lower()
    if re.search(r"[yd]", low):
        return True
    if re.search(r"[hs]", low) and re.search(r"[m:]", low):
        return True
    return False


def _read_date_styles(zf):
    """返回列表：下标为 cellXfs 索引，值为该样式是否日期格式。"""
    try:
        data = zf.read("xl/styles.xml")
    except KeyError:
        return []
    root = ET.fromstring(data)
    custom = {}
    for node in root.iter():
        if _local(node.tag) == "numFmt":
            try:
                fid = int(node.get("numFmtId"))
            except (TypeError, ValueError):
                continue
            custom[fid] = node.get("formatCode") or ""
    cell_xfs = None
    for node in root.iter():
        if _local(node.tag) == "cellXfs":
            cell_xfs = node
            break
    if cell_xfs is None:
        return []
    result = []
    for xf in cell_xfs:
        if _local(xf.tag) != "xf":
            continue
        try:
            fid = int(xf.get("numFmtId") or 0)
        except ValueError:
            fid = 0
        if fid in _BUILTIN_DATE_FMTS:
            result.append(True)
        elif fid in custom:
            result.append(_format_code_is_date(custom[fid]))
        else:
            result.append(False)
    return result


def _serial_to_date(value, date1904=False):
    try:
        serial = float(value)
    except (TypeError, ValueError):
        return value
    if date1904:
        base = _dt.datetime(1904, 1, 1)
    elif serial < 60:
        base = _dt.datetime(1899, 12, 31)
    else:
        base = _dt.datetime(1899, 12, 30)
    days = int(serial)
    frac = serial - days
    seconds = round(frac * 86400)
    dt = base + _dt.timedelta(days=days, seconds=seconds)
    if dt.hour == 0 and dt.minute == 0 and dt.second == 0:
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _inline_text(elem):
    parts = []
    for node in elem.iter():
        if _local(node.tag) == "t":
            parts.append(node.text or "")
    return "".join(parts)


def _cell_text(cell, shared, date_styles, raw_numbers, date1904):
    ctype = cell.get("t")
    if ctype == "inlineStr":
        node = _find_child(cell, "is")
        return _inline_text(node) if node is not None else ""
    v_node = _find_child(cell, "v")
    if v_node is None or v_node.text is None:
        return ""
    v = v_node.text
    if ctype == "s":
        try:
            idx = int(v)
        except ValueError:
            return ""
        return shared[idx] if 0 <= idx < len(shared) else ""
    if ctype == "b":
        if v == "1":
            return "TRUE"
        if v == "0":
            return "FALSE"
        return ""
    if ctype in ("str", "e"):
        return v
    style_idx = cell.get("s")
    is_date = False
    if date_styles and style_idx is not None:
        try:
            si = int(style_idx)
        except ValueError:
            si = -1
        if 0 <= si < len(date_styles):
            is_date = date_styles[si]
    if is_date and not raw_numbers:
        return _serial_to_date(v, date1904)
    return v


def _parse_sheet_xml(data, shared, date_styles, raw_numbers, date1904):
    """解析单个工作表 XML，返回 (cells, merges)。

    cells: {row_idx: {col_idx: text}}（1-based/0-based 混合见下：row_idx 1-based，col 0-based）
    merges: [(r1, c1, r2, c2)]（row 1-based，col 0-based）
    """
    root = ET.fromstring(data)
    cells = {}
    merges = []
    sheet_data = None
    merge_cells = None
    for node in root:
        name = _local(node.tag)
        if name == "sheetData":
            sheet_data = node
        elif name == "mergeCells":
            merge_cells = node
    if sheet_data is not None:
        last_row = 0
        for row in sheet_data:
            if _local(row.tag) != "row":
                continue
            r_attr = row.get("r")
            try:
                row_idx = int(r_attr) if r_attr else last_row + 1
            except ValueError:
                row_idx = last_row + 1
            last_row = row_idx
            row_cells = cells.setdefault(row_idx, {})
            last_col = -1
            for cell in row:
                if _local(cell.tag) != "c":
                    continue
                ref = cell.get("r")
                col_idx = None
                if ref:
                    m = _CELL_REF_RE.match(ref)
                    if m:
                        col_idx = _col_to_index(m.group(1))
                if col_idx is None:
                    col_idx = last_col + 1
                last_col = col_idx
                value = _cell_text(cell, shared, date_styles, raw_numbers, date1904)
                row_cells[col_idx] = value
    if merge_cells is not None:
        for node in merge_cells:
            if _local(node.tag) != "mergeCell":
                continue
            ref = node.get("ref") or ""
            m = _MERGE_REF_RE.match(ref)
            if not m:
                continue
            c1 = _col_to_index(m.group(1))
            r1 = int(m.group(2))
            c2 = _col_to_index(m.group(3))
            r2 = int(m.group(4))
            if r2 < r1:
                r1, r2 = r2, r1
            if c2 < c1:
                c1, c2 = c2, c1
            merges.append((r1, c1, r2, c2))
    return cells, merges


def _apply_merges(cells, merges, merge_fill):
    for r1, c1, r2, c2 in merges:
        anchor = cells.get(r1, {}).get(c1, "")
        for r in range(r1, r2 + 1):
            row_cells = cells.setdefault(r, {})
            for c in range(c1, c2 + 1):
                if r == r1 and c == c1:
                    continue
                row_cells[c] = anchor if merge_fill else ""


def _grid_rows(cells):
    ordered = []
    for r in sorted(cells):
        row_cells = cells[r]
        if not row_cells:
            continue
        if all(not str(v).strip() for v in row_cells.values()):
            continue
        ordered.append((r, row_cells))
    if not ordered:
        return []
    max_col = -1
    for _, row_cells in ordered:
        if row_cells:
            max_col = max(max_col, max(row_cells.keys()))
    width = max_col + 1
    if width <= 0:
        return []
    rows = []
    for _, row_cells in ordered:
        rows.append([row_cells.get(c, "") for c in range(width)])
    return rows


def _escape_md(text):
    text = str(text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("|", "\\|")
    text = text.replace("\n", "<br>")
    return text


def _render_table(rows):
    if not rows:
        return []
    width = max(len(r) for r in rows)
    lines = []
    header = rows[0] + [""] * (width - len(rows[0]))
    lines.append("| " + " | ".join(_escape_md(v) for v in header) + " |")
    lines.append("| " + " | ".join(["---"] * width) + " |")
    for row in rows[1:]:
        padded = row + [""] * (width - len(row))
        lines.append("| " + " | ".join(_escape_md(v) for v in padded) + " |")
    return lines


def extract_sheets(src, only_sheet=None, include_hidden=False,
                   merge_fill=False, raw_numbers=False):
    """读取 xlsx，返回列表 [{name, hidden, rows}]（rows 为原样单元格文本，未截断）。"""
    with zipfile.ZipFile(src, "r") as zf:
        sheets, date1904 = _read_workbook(zf)
        shared = _read_shared_strings(zf)
        date_styles = _read_date_styles(zf)
        results = []
        for sheet in sheets:
            if only_sheet is not None and sheet["name"] != only_sheet:
                continue
            if sheet["hidden"] and not include_hidden:
                continue
            path = sheet.get("path")
            if not path:
                raise ValueError("工作表 %s 缺少对应的 XML 路径" % sheet["name"])
            try:
                data = zf.read(path)
            except KeyError:
                raise ValueError("工作表 %s 的 XML 缺失：%s" % (sheet["name"], path))
            cells, merges = _parse_sheet_xml(
                data, shared, date_styles, raw_numbers, date1904)
            _apply_merges(cells, merges, merge_fill)
            rows = _grid_rows(cells)
            results.append({
                "name": sheet["name"],
                "hidden": sheet["hidden"],
                "rows": rows,
            })
    return results


def _truncate_rows(rows, max_rows):
    """返回 (rows, original_row_count, truncated)。保留表头，限制数据行数。"""
    total = len(rows)
    if max_rows is None or total <= 1 or (total - 1) <= max_rows:
        return rows, total, False
    return rows[:1 + max_rows], total, True


def to_markdown(results, max_rows=None):
    parts = []
    for sheet in results:
        rows = [list(r) for r in sheet["rows"]]
        rows, total, truncated = _truncate_rows(rows, max_rows)
        lines = ["## " + sheet["name"], ""]
        table = _render_table(rows)
        if table:
            lines.extend(table)
        if truncated:
            lines.append("")
            lines.append("*…（已截断，仅显示前 %d 行数据，原共 %d 行）*"
                         % (max_rows, total - 1))
        parts.append("\n".join(lines))
    if not parts:
        return ""
    return "\n\n".join(parts) + "\n"


def to_json_obj(results, max_rows=None):
    sheets = []
    for sheet in results:
        rows = [list(r) for r in sheet["rows"]]
        rows, _total, _truncated = _truncate_rows(rows, max_rows)
        sheets.append({
            "name": sheet["name"],
            "rows": rows,
        })
    return {"sheets": sheets}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="XLSX -> Markdown（纯标准库解析 OOXML）")
    ap.add_argument("src", help="输入 .xlsx 文件")
    ap.add_argument("-o", "--output", default=None,
                    help="输出文件（Markdown；--json 时为 JSON；默认与源文件同名的 .md）")
    ap.add_argument("--sheet", default=None, metavar="NAME",
                    help="只导出指定名称的工作表")
    ap.add_argument("--max-rows", type=int, default=None, metavar="N",
                    help="每个工作表最多保留 N 行数据（不含表头），超出加省略说明")
    ap.add_argument("--json", action="store_true",
                    help="输出结构化 JSON（sheets → rows）；未给 -o 时打到标准输出")
    ap.add_argument("--include-hidden", action="store_true",
                    help="包含隐藏工作表（默认跳过）")
    ap.add_argument("--merge-fill", action="store_true",
                    help="合并单元格用左上角首值填满整个区域（默认其余置空）")
    ap.add_argument("--raw-numbers", action="store_true",
                    help="保留日期/数字单元格的原始数值（不按 numberFormat 转日期）")
    a = ap.parse_args(argv)

    if a.max_rows is not None and a.max_rows < 0:
        sys.stderr.write("[错误] --max-rows 不能为负数\n")
        return 1

    try:
        results = extract_sheets(
            a.src,
            only_sheet=a.sheet,
            include_hidden=a.include_hidden,
            merge_fill=a.merge_fill,
            raw_numbers=a.raw_numbers,
        )
    except FileNotFoundError:
        sys.stderr.write("[错误] 找不到文件：%s\n" % a.src)
        return 1
    except zipfile.BadZipFile:
        sys.stderr.write("[错误] 不是有效的 xlsx（zip 损坏或格式不对）：%s\n" % a.src)
        return 1
    except (ValueError, ET.ParseError, OSError, UnicodeDecodeError) as e:
        sys.stderr.write("[错误] 解析 xlsx 失败：%s\n" % e)
        return 1

    if a.sheet is not None and not results:
        sys.stderr.write("[错误] 未找到工作表：%s\n" % a.sheet)
        return 1

    if a.json:
        payload = json.dumps(to_json_obj(results, a.max_rows),
                             ensure_ascii=False, indent=2)
        if a.output:
            with open(a.output, "w", encoding="utf-8") as f:
                f.write(payload + "\n")
            sys.stderr.write("[完成] %s -> %s\n" % (a.src, a.output))
        else:
            sys.stdout.write(payload + "\n")
        return 0

    md = to_markdown(results, a.max_rows)
    out = a.output or (re.sub(r"\.xlsx$", "", a.src, flags=re.IGNORECASE) + ".md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    if not results:
        sys.stderr.write("[提示] 没有可导出的工作表（空工作簿或被隐藏表过滤）\n")
    sys.stderr.write("[完成] %s -> %s（%d 个工作表）\n" % (a.src, out, len(results)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
