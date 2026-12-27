# -*- coding: utf-8 -*-
"""从 Markdown 中抽取围栏代码块，可选做 Python 语法检查（纯标准库）。

用法：
  python scripts/snippet_extract.py a.md
  python scripts/snippet_extract.py a.md --lang python
  python scripts/snippet_extract.py a.md --out snippets/
  python scripts/snippet_extract.py a.md --check-syntax
  python scripts/snippet_extract.py a.md --check-syntax --strict
  python scripts/snippet_extract.py a.md --json

围栏：
  支持 ``` 与 ~~~ 两种围栏，可带属性（```python title="x"）；
  4 空格缩进的代码块不算围栏；未闭合围栏一直读到文末并标记 closed=false；
  嵌套围栏要求闭合围栏与开启围栏同字符且长度不短于开启围栏。

输出：
  默认每块一行：`#<index> <lang> L<line_start>-L<line_end> <chars> chars`；
  --json 输出 {file, blocks, errors, summary}；
  --out DIR 写出 NNN.<ext>（未知语言用 .txt）。

退出码：
  0 正常；--strict 且存在语法错误或未闭合围栏时为 1；输入/参数错误为 1。
"""
import argparse
import ast
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

OPEN_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")

EXT_MAP = {
    "python": ".py", "py": ".py",
    "javascript": ".js", "js": ".js",
    "typescript": ".ts", "ts": ".ts",
    "json": ".json",
    "bash": ".sh", "sh": ".sh", "shell": ".sh", "zsh": ".sh",
    "yaml": ".yaml", "yml": ".yaml",
    "toml": ".toml",
    "markdown": ".md", "md": ".md",
    "html": ".html",
    "css": ".css",
    "sql": ".sql",
    "xml": ".xml",
    "c": ".c", "h": ".h",
    "cpp": ".cpp", "c++": ".cpp",
    "java": ".java",
    "go": ".go",
    "rust": ".rs", "rs": ".rs",
    "ruby": ".rb", "rb": ".rb",
    "php": ".php",
    "powershell": ".ps1", "ps1": ".ps1",
    "ini": ".ini",
    "csv": ".csv",
    "text": ".txt", "txt": ".txt", "plaintext": ".txt",
}


def parse_info(info):
    """从围栏信息串里取语言（首个空白分隔 token，小写）；其余属性忽略。"""
    stripped = info.strip()
    if not stripped:
        return ""
    return stripped.split()[0].lower()


def extract_blocks(text):
    """扫描 Markdown 文本，返回代码块列表（含未闭合围栏）。"""
    lines = text.splitlines()
    blocks = []
    i = 0
    total = len(lines)
    while i < total:
        m = OPEN_RE.match(lines[i])
        if not m:
            i += 1
            continue
        fence, info = m.group(2), m.group(3)
        char = fence[0]
        if char == "`" and "`" in info:
            i += 1
            continue
        info = info.rstrip("\r")
        lang = parse_info(info)
        open_line = i + 1
        close_re = re.compile(r"^ {0,3}" + re.escape(char) + "{%d,}[ \t]*$" % len(fence))
        content = []
        j = i + 1
        closed = False
        close_line = total
        while j < total:
            if close_re.match(lines[j]):
                closed = True
                close_line = j + 1
                break
            content.append(lines[j])
            j += 1
        body = "\n".join(content)
        blocks.append({
            "index": len(blocks) + 1,
            "lang": lang,
            "line_start": open_line,
            "line_end": close_line,
            "content_start": open_line + 1,
            "chars": len(body),
            "closed": closed,
            "content": body,
        })
        i = close_line if closed else total
    return blocks


def check_python(block):
    """用 ast.parse 检查单个 python 代码块，返回语法错误信息或 None。"""
    try:
        ast.parse(block["content"])
    except SyntaxError as exc:
        content_line = exc.lineno if exc.lineno else 1
        return {
            "index": block["index"],
            "line": block["content_start"] + content_line - 1,
            "content_line": content_line,
            "offset": exc.offset,
            "message": exc.msg or str(exc),
        }
    return None


def extension_for(lang):
    return EXT_MAP.get(lang, ".txt")


def build_result(path, blocks, check_syntax, out_dir=None):
    errors = []
    if check_syntax:
        for block in blocks:
            if block["lang"] in ("python", "py"):
                err = check_python(block)
                if err:
                    errors.append(err)
    out_files = {}
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        for block in blocks:
            name = "%03d%s" % (block["index"], extension_for(block["lang"]))
            full = os.path.join(out_dir, name)
            with open(full, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(block["content"])
            out_files[block["index"]] = full
    public_blocks = []
    for block in blocks:
        item = {k: block[k] for k in
                ("index", "lang", "line_start", "line_end", "chars", "closed")}
        if block["index"] in out_files:
            item["file"] = out_files[block["index"]]
        public_blocks.append(item)
    unclosed = [b["index"] for b in blocks if not b["closed"]]
    return {
        "file": path,
        "blocks": public_blocks,
        "errors": errors,
        "unclosed": unclosed,
        "summary": {
            "blocks": len(public_blocks),
            "syntax_errors": len(errors),
            "unclosed": len(unclosed),
        },
    }


def emit_human(result):
    blocks = result["blocks"]
    if not blocks:
        print("未发现代码块")
        return
    for b in blocks:
        suffix = "" if b["closed"] else " (未闭合)"
        lang = b["lang"] or "-"
        line = "#%d %s L%d-L%d %d chars%s" % (
            b["index"], lang, b["line_start"], b["line_end"], b["chars"], suffix)
        if "file" in b:
            line += " -> %s" % b["file"]
        print(line)
    for err in result["errors"]:
        print("语法错误 #%d L%d (块内第 %d 行): %s" % (
            err["index"], err["line"], err["content_line"], err["message"]))
    if result["unclosed"]:
        print("未闭合围栏：%s" % ", ".join("#%d" % idx for idx in result["unclosed"]),
              file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="snippet_extract.py",
        description="从 Markdown 抽取围栏代码块，可选语法检查（纯标准库）。",
    )
    parser.add_argument("file", help="待处理的 Markdown 文件")
    parser.add_argument("--lang", help="只保留指定语言的代码块（大小写不敏感）")
    parser.add_argument("--out", metavar="DIR", help="把每个代码块写成 NNN.<ext> 到该目录")
    parser.add_argument("--check-syntax", action="store_true",
                        help="对 python 代码块做 ast.parse 语法检查")
    parser.add_argument("--strict", action="store_true",
                        help="存在语法错误或未闭合围栏时退出码为 1")
    parser.add_argument("--json", action="store_true", help="输出结构化 JSON")
    args = parser.parse_args(argv)

    if not os.path.isfile(args.file):
        print("错误：文件不存在或不是文件：%s" % args.file, file=sys.stderr)
        return 1
    try:
        with open(args.file, "r", encoding="utf-8") as fh:
            text = fh.read()
    except UnicodeDecodeError as exc:
        print("错误：文件不是有效 UTF-8：%s（%s）" % (args.file, exc), file=sys.stderr)
        return 1
    except OSError as exc:
        print("错误：读取失败：%s（%s）" % (args.file, exc), file=sys.stderr)
        return 1

    blocks = extract_blocks(text)
    if args.lang:
        wanted = args.lang.lower()
        blocks = [b for b in blocks if b["lang"] == wanted]

    if args.out and os.path.exists(args.out) and not os.path.isdir(args.out):
        print("错误：--out 路径不是目录：%s" % args.out, file=sys.stderr)
        return 1

    result = build_result(args.file, blocks, args.check_syntax, args.out)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        emit_human(result)

    if args.strict and (result["errors"] or result["unclosed"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
