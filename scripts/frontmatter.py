# -*- coding: utf-8 -*-
"""Markdown YAML frontmatter 读写（纯标准库，不依赖 PyYAML，仅支持常用子集）。

用法：
  python scripts/frontmatter.py get FILE [KEY] [--json]
  python scripts/frontmatter.py set FILE KEY VALUE [--raw]
  python scripts/frontmatter.py set FILE KEY --delete
  python scripts/frontmatter.py check FILE [--strict]

支持的值类型：
  字符串（含单/双引号）、数字（整数/浮点）、布尔（true/false）、
  简单列表（``- item`` 块或 ``[a, b]`` 行内形式）、嵌套一层映射。

分工：
  解析与写回以本脚本为准；w18 的 ``meta_extract.py`` 若已合并，其
  ``title/author/date/keywords`` 的简单 ``key: value`` 口径与本脚本保持一致
  （当前 w18 未合并，本脚本独立实现）。

退出码：
  0 成功
  1 文件/键/语法错误，或 check --strict 发现问题
  2 参数用法错误（如 VALUE 与 --delete 同时给出或都没给）
"""
import argparse
import json
import re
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

INT_RE = re.compile(r"^[+-]?\d+$")
FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?$")
SPECIAL_LEAD = "[]{}#&*!|>%@`\"'?,:"

DOUBLE_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    '"': '"',
    "\\": "\\",
}


class FrontmatterError(Exception):
    """文件读取、编码或用户输入错误（转为干净报错，不直出 traceback）。"""


def _parse_double_quoted(text):
    chars = []
    i = 1
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            if i + 1 >= len(text):
                return None, "引号未闭合"
            nxt = text[i + 1]
            chars.append(DOUBLE_ESCAPES.get(nxt, nxt))
            i += 2
            continue
        if ch == '"':
            if text[i + 1:].strip():
                return None, "引号后有多余内容"
            return "".join(chars), None
        chars.append(ch)
        i += 1
    return None, "引号未闭合"


def _parse_single_quoted(text):
    chars = []
    i = 1
    while i < len(text):
        ch = text[i]
        if ch == "'":
            if i + 1 < len(text) and text[i + 1] == "'":
                chars.append("'")
                i += 2
                continue
            if text[i + 1:].strip():
                return None, "引号后有多余内容"
            return "".join(chars), None
        chars.append(ch)
        i += 1
    return None, "引号未闭合"


def _split_inline_list(inner):
    items = []
    buf = []
    quote = None
    i = 0
    while i < len(inner):
        ch = inner[i]
        if quote:
            buf.append(ch)
            if quote == '"' and ch == "\\" and i + 1 < len(inner):
                buf.append(inner[i + 1])
                i += 2
                continue
            if ch == quote:
                if quote == "'" and i + 1 < len(inner) and inner[i + 1] == "'":
                    buf.append(inner[i + 1])
                    i += 2
                    continue
                quote = None
        elif ch in "\"'":
            quote = ch
            buf.append(ch)
        elif ch == ",":
            items.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    if quote:
        return None, "引号未闭合"
    if buf or inner.strip():
        items.append("".join(buf).strip())
    return items, None


def parse_value(text):
    """把单个前沿/行内值解析为 Python 值；返回 (value, error_or_None)。"""
    raw = text.strip()
    if raw == "":
        return "", None
    if raw[0] == '"':
        return _parse_double_quoted(raw)
    if raw[0] == "'":
        return _parse_single_quoted(raw)
    if raw[0] == "[":
        if not raw.endswith("]"):
            return None, "列表未闭合（缺少 ]）"
        inner = raw[1:-1]
        if inner.strip() == "":
            return [], None
        items, err = _split_inline_list(inner)
        if err:
            return None, err
        values = []
        for item in items:
            if item == "":
                return None, "列表存在空项"
            val, item_err = parse_value(item)
            if item_err:
                return None, item_err
            values.append(val)
        return values, None
    low = raw.lower()
    if low in ("true", "false"):
        return low == "true", None
    if INT_RE.match(raw):
        return int(raw), None
    if FLOAT_RE.match(raw):
        return float(raw), None
    return raw, None


def split_frontmatter(text):
    """从规范化后的文本（LF、无 BOM）切出 frontmatter 区与正文。"""
    lines = text.split("\n")
    if not lines or lines[0].rstrip() != "---":
        return {
            "has_frontmatter": False,
            "closed": False,
            "lines": [],
            "body": text,
            "after": False,
            "errors": [],
        }
    close = None
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            close = i
            break
    if close is None:
        return {
            "has_frontmatter": True,
            "closed": False,
            "lines": lines[1:],
            "body": "",
            "after": False,
            "errors": ["frontmatter 未闭合（缺少结束的 ---）"],
        }
    return {
        "has_frontmatter": True,
        "closed": True,
        "lines": lines[1:close],
        "body": "\n".join(lines[close + 1:]),
        "after": close + 1 < len(lines),
        "errors": [],
    }


def parse_lines(lines, start_line=2):
    """解析 frontmatter 内容行；返回 {"data": dict, "errors": [str]}。"""
    data = {}
    seen = set()
    errors = []
    parent_key = None
    parent_kind = None
    parent_indent = None

    for idx, line in enumerate(lines):
        lineno = start_line + idx
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lead = line[:len(line) - len(line.lstrip(" \t"))]
        if "\t" in lead:
            errors.append("第 %d 行：不允许 tab 缩进" % lineno)
            continue
        indent = len(line) - len(line.lstrip(" "))

        if indent == 0 and not (stripped == "-" or stripped.startswith("- ")):
            parent_key = None
            parent_kind = None
            parent_indent = None
            if ":" not in stripped:
                errors.append("第 %d 行：无法解析，应为 key: value" % lineno)
                continue
            key, rest = stripped.split(":", 1)
            key = key.strip()
            rest = rest.strip()
            if not key or any(ch.isspace() for ch in key):
                errors.append("第 %d 行：键名无效：%s" % (lineno, key or stripped))
                continue
            if key in seen:
                errors.append("第 %d 行：重复键：%s" % (lineno, key))
                continue
            seen.add(key)
            if rest == "":
                data[key] = ""
                parent_key = key
            else:
                val, err = parse_value(rest)
                if err:
                    errors.append("第 %d 行：%s" % (lineno, err))
                    data[key] = rest
                else:
                    data[key] = val
            continue

        if parent_key is None:
            errors.append("第 %d 行：非法缩进（缺少对应的上级键）" % lineno)
            continue

        is_item = stripped == "-" or stripped.startswith("- ")
        if is_item:
            item_text = stripped[1:].strip()
            if item_text == "":
                errors.append("第 %d 行：列表项为空" % lineno)
                continue
            if parent_kind == "map":
                errors.append("第 %d 行：非法缩进（列表项与映射混用）" % lineno)
                continue
            if parent_indent is None:
                parent_indent = indent
            elif indent != parent_indent:
                errors.append("第 %d 行：非法缩进（列表项缩进不一致）" % lineno)
                continue
            val, err = parse_value(item_text)
            if err:
                errors.append("第 %d 行：%s" % (lineno, err))
                continue
            if parent_kind != "list":
                data[parent_key] = []
                parent_kind = "list"
            data[parent_key].append(val)
            continue

        if indent == 0:
            errors.append("第 %d 行：非法缩进" % lineno)
            continue
        if parent_kind == "list":
            errors.append("第 %d 行：非法缩进（列表项下不能再嵌套）" % lineno)
            continue
        if ":" not in stripped:
            errors.append("第 %d 行：无法解析，应为 key: value" % lineno)
            continue
        if parent_indent is None:
            parent_indent = indent
        elif indent != parent_indent:
            errors.append("第 %d 行：非法缩进（嵌套层级不一致）" % lineno)
            continue
        nkey, nrest = stripped.split(":", 1)
        nkey = nkey.strip()
        nrest = nrest.strip()
        if not nkey or any(ch.isspace() for ch in nkey):
            errors.append("第 %d 行：键名无效：%s" % (lineno, nkey or stripped))
            continue
        if parent_kind != "map":
            data[parent_key] = {}
            parent_kind = "map"
        if nkey in data[parent_key]:
            errors.append("第 %d 行：重复键：%s.%s" % (lineno, parent_key, nkey))
            continue
        val, err = parse_value(nrest)
        if err:
            errors.append("第 %d 行：%s" % (lineno, err))
            data[parent_key][nkey] = nrest
        else:
            data[parent_key][nkey] = val

    return {"data": data, "errors": errors}


def _needs_quote(text):
    if text == "" or text != text.strip():
        return True
    if "\n" in text or "\r" in text or "\t" in text:
        return True
    low = text.lower()
    if low in ("true", "false"):
        return True
    if INT_RE.match(text) or FLOAT_RE.match(text):
        return True
    if text[0] in SPECIAL_LEAD or text.startswith("- "):
        return True
    if ": " in text or " #" in text or text.endswith(":"):
        return True
    return False


def _quote_string(text):
    escaped = (text.replace("\\", "\\\\").replace('"', '\\"')
               .replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r"))
    return '"' + escaped + '"'


def serialize_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if value is None:
        return ""
    if isinstance(value, list):
        return "[" + ", ".join(serialize_value(item) for item in value) + "]"
    if isinstance(value, dict):
        return ""
    text = str(value)
    return _quote_string(text) if _needs_quote(text) else text


def dumps_frontmatter(data):
    """把数据序列化为 frontmatter 内容（不含首尾 --- 围栏）。"""
    lines = []
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append("%s:" % key)
            for sub_key, sub_value in value.items():
                lines.append("  %s: %s" % (sub_key, serialize_value(sub_value)))
        else:
            lines.append("%s: %s" % (key, serialize_value(value)))
    return "\n".join(lines)


def plain_value(value):
    if isinstance(value, dict):
        return dumps_frontmatter(value)
    if isinstance(value, list):
        return serialize_value(value)
    if isinstance(value, str):
        return value
    return serialize_value(value)


def read_document(path):
    p = Path(path)
    if not p.exists():
        raise FrontmatterError("文件不存在：%s" % path)
    if not p.is_file():
        raise FrontmatterError("不是文件：%s" % path)
    raw = p.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FrontmatterError("文件不是合法 UTF-8：%s" % exc)
    bom = text.startswith("\ufeff")
    if bom:
        text = text[1:]
    newline = "\r\n" if "\r\n" in text else "\n"
    return {
        "path": p,
        "bom": bom,
        "newline": newline,
        "text": text.replace("\r\n", "\n"),
    }


def load_parsed(doc):
    split = split_frontmatter(doc["text"])
    parsed = parse_lines(split["lines"], 2) if split["has_frontmatter"] else {"data": {}, "errors": []}
    errors = list(split["errors"]) + list(parsed["errors"])
    return split, parsed, errors


def write_document(doc, data):
    split = split_frontmatter(doc["text"])
    block = dumps_frontmatter(data)
    body_block = ("---\n" + block + "\n---") if block else "---\n---"
    if split["has_frontmatter"] and split["closed"]:
        text = body_block
        if split["after"]:
            text += "\n" + split["body"]
    else:
        text = body_block + "\n" + doc["text"]
    if doc["newline"] == "\r\n":
        text = text.replace("\n", "\r\n")
    if doc["bom"]:
        text = "\ufeff" + text
    doc["path"].write_bytes(text.encode("utf-8"))


def cmd_get(args):
    doc = read_document(args.file)
    split, parsed, errors = load_parsed(doc)
    if errors:
        for err in errors:
            sys.stderr.write("[错误] %s\n" % err)
        return 1
    data = parsed["data"]
    if args.key is None:
        if args.json:
            sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        else:
            block = dumps_frontmatter(data)
            if block:
                sys.stdout.write(block + "\n")
        return 0
    if args.key not in data:
        sys.stderr.write("[错误] 键不存在：%s\n" % args.key)
        return 1
    value = data[args.key]
    if args.json:
        sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
    elif isinstance(value, dict):
        if value:
            sys.stdout.write(dumps_frontmatter(value) + "\n")
    else:
        sys.stdout.write(plain_value(value) + "\n")
    return 0


def cmd_set(args):
    if args.delete and args.value is not None:
        sys.stderr.write("[错误] VALUE 与 --delete 不能同时使用\n")
        return 2
    if not args.delete and args.value is None:
        sys.stderr.write("[错误] 缺少 VALUE（删除键请用 --delete）\n")
        return 2
    doc = read_document(args.file)
    split, parsed, errors = load_parsed(doc)
    if errors:
        for err in errors:
            sys.stderr.write("[错误] %s\n" % err)
        return 1
    data = parsed["data"]
    if args.delete:
        if args.key not in data:
            sys.stderr.write("[错误] 键不存在：%s\n" % args.key)
            return 1
        del data[args.key]
    else:
        if args.raw:
            value = args.value
        else:
            value, err = parse_value(args.value)
            if err:
                sys.stderr.write("[错误] VALUE 无法解析：%s\n" % err)
                return 1
        data[args.key] = value
    write_document(doc, data)
    return 0


def cmd_check(args):
    doc = read_document(args.file)
    split = split_frontmatter(doc["text"])
    if not split["has_frontmatter"]:
        sys.stdout.write("无 frontmatter\n")
        return 0
    parsed = parse_lines(split["lines"], 2)
    errors = list(split["errors"]) + list(parsed["errors"])
    if not errors:
        sys.stdout.write("frontmatter 语法正确\n")
        return 0
    for err in errors:
        sys.stdout.write("[问题] %s\n" % err)
    sys.stdout.write("共发现 %d 个问题\n" % len(errors))
    return 1 if args.strict else 0


def build_parser():
    ap = argparse.ArgumentParser(
        prog="frontmatter",
        description="读写 Markdown YAML frontmatter（纯标准库，仅支持常用子集）。",
    )
    sub = ap.add_subparsers(dest="command", required=True)

    p_get = sub.add_parser("get", help="读取整段或单个键")
    p_get.add_argument("file", help="Markdown 文件")
    p_get.add_argument("key", nargs="?", default=None, help="要读取的键（省略则输出整段）")
    p_get.add_argument("--json", action="store_true", help="输出结构化 JSON")

    p_set = sub.add_parser("set", help="写入/更新/删除键")
    p_set.add_argument("file", help="Markdown 文件")
    p_set.add_argument("key", help="要写入的键")
    p_set.add_argument("value", nargs="?", default=None,
                       help="键值；数字/布尔自动类型化，--delete 时省略")
    p_set.add_argument("--raw", action="store_true", help="强制把 VALUE 当字符串写入")
    p_set.add_argument("--delete", action="store_true", help="删除该键（不需要 VALUE）")

    p_check = sub.add_parser("check", help="校验 frontmatter 语法")
    p_check.add_argument("file", help="Markdown 文件")
    p_check.add_argument("--strict", action="store_true", help="发现问题时退出码为 1")
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        if args.command == "get":
            return cmd_get(args)
        if args.command == "set":
            return cmd_set(args)
        if args.command == "check":
            return cmd_check(args)
    except FrontmatterError as exc:
        sys.stderr.write("[错误] %s\n" % exc)
        return 1
    except OSError as exc:
        sys.stderr.write("[错误] 读写失败：%s\n" % exc)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
