# -*- coding: utf-8 -*-
"""Jupyter Notebook (.ipynb) -> Markdown。

- markdown cell 原样转；code cell 用带语言的围栏代码块输出
- ``--with-outputs``：可选保留纯文本输出（超长输出截断）
- ``--extract-images DIR``：可选把 image/png 输出落盘并内联引用；默认忽略二进制
- 纯标准库实现

用法：

    python scripts/ipynb_to_md.py <in.ipynb> [-o out.md] [--with-outputs] [--extract-images DIR]
"""
import argparse
import base64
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


def die(msg):
    print("错误：%s" % msg, file=sys.stderr)
    return 1


MAX_OUTPUT_CHARS = 2000


def cell_source(cell):
    src = cell.get("source", "")
    if isinstance(src, list):
        return "".join(str(x) for x in src)
    return str(src)


def notebook_language(nb):
    md = nb.get("metadata") or {}
    ks = md.get("kernelspec") or {}
    lang = ks.get("language") or (md.get("language_info") or {}).get("name")
    if lang:
        return str(lang).strip().lower()
    return ""


def truncate_output(text, limit=MAX_OUTPUT_CHARS):
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n…（输出过长，已截断）"


def collect_output_text(output):
    otype = output.get("output_type", "")
    if otype == "stream":
        txt = output.get("text", "")
        return "".join(txt) if isinstance(txt, list) else str(txt)
    if otype in ("execute_result", "display_data"):
        data = output.get("data") or {}
        txt = data.get("text/plain")
        if txt is None:
            return ""
        return "".join(txt) if isinstance(txt, list) else str(txt)
    if otype == "error":
        tb = output.get("traceback") or []
        msg = output.get("ename", "") + ": " + output.get("evalue", "")
        body = "\n".join(line for line in tb if line) if tb else msg
        return body or msg
    return ""


def extract_pngs(cell, index, out_dir):
    paths = []
    if not out_dir:
        return paths
    outputs = cell.get("outputs") or []
    for oi, output in enumerate(outputs):
        data = output.get("data") or {}
        png = data.get("image/png")
        if not png:
            continue
        if isinstance(png, list):
            png = "".join(png)
        try:
            raw = base64.b64decode(png)
        except Exception:
            continue
        os.makedirs(out_dir, exist_ok=True)
        name = "cell%02d_out%02d.png" % (index, oi + 1)
        path = os.path.join(out_dir, name)
        with open(path, "wb") as f:
            f.write(raw)
        paths.append(name)
    return paths


def convert(nb, with_outputs=False, extract_images=None, image_prefix=None):
    cells = nb.get("cells")
    if not isinstance(cells, list):
        raise ValueError("Notebook 缺少 cells 数组")
    lang = notebook_language(nb)
    blocks = []
    code_idx = 0

    for cell in cells:
        if not isinstance(cell, dict):
            continue
        ctype = cell.get("cell_type")
        src = cell_source(cell).rstrip("\n")
        if ctype == "markdown":
            if src.strip():
                blocks.append(src)
        elif ctype == "code":
            code_idx += 1
            if src.strip():
                blocks.append("```%s\n%s\n```" % (lang, src))
            if extract_images:
                for name in extract_pngs(cell, code_idx, extract_images):
                    ref = name if not image_prefix else image_prefix.rstrip("/") + "/" + name
                    blocks.append("![输出图像 %s](%s)" % (name, ref))
            if with_outputs:
                out_parts = []
                for output in cell.get("outputs") or []:
                    if not isinstance(output, dict):
                        continue
                    txt = collect_output_text(output)
                    if txt.strip():
                        out_parts.append(truncate_output(txt.rstrip("\n")))
                if out_parts:
                    blocks.append("```text\n%s\n```" % "\n".join(out_parts))
        elif ctype == "raw":
            if src.strip():
                blocks.append(src)
    return "\n\n".join(blocks).strip() + "\n" if blocks else ""


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="ipynb_to_md",
        description="Jupyter Notebook (.ipynb) -> Markdown：markdown cell + 代码块，可选输出与图片落盘")
    ap.add_argument("input", help="输入 .ipynb 文件")
    ap.add_argument("-o", "--output", default=None, help="输出 .md（默认同名同目录）")
    ap.add_argument("--with-outputs", action="store_true", help="保留 code cell 的纯文本输出（截断超长）")
    ap.add_argument("--extract-images", metavar="DIR", default=None,
                    help="把 image/png 输出落盘到该目录并内联引用")
    args = ap.parse_args(argv)

    src = args.input
    if not os.path.isfile(src):
        return die("文件不存在：%s" % src)
    out = args.output or os.path.splitext(src)[0] + ".md"

    try:
        with open(src, "r", encoding="utf-8-sig") as f:
            nb = json.load(f)
        if not isinstance(nb, dict):
            raise ValueError("Notebook 顶层不是 JSON 对象")
        prefix = None
        if args.extract_images:
            prefix = os.path.relpath(os.path.abspath(args.extract_images),
                                     os.path.dirname(os.path.abspath(out))).replace(os.sep, "/")
        md = convert(nb, args.with_outputs, args.extract_images, prefix)
    except json.JSONDecodeError as e:
        return die("Notebook JSON 解析失败：%s" % e)
    except Exception as e:
        return die("转换失败：%s" % e)

    try:
        with open(out, "w", encoding="utf-8") as f:
            f.write(md)
    except Exception as e:
        return die("写入失败：%s" % e)
    print("已输出：%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
