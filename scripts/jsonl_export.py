# -*- coding: utf-8 -*-
"""Markdown → JSONL 记录导出（基于 chunking 标题分块内核）。

用法：
    python scripts/jsonl_export.py input.md
    python scripts/jsonl_export.py input.md -o records.jsonl --split h2
    python scripts/jsonl_export.py --dir docs --recursive -o records.jsonl
    python scripts/jsonl_export.py input.md --include-frontmatter -o records.jsonl
    python scripts/jsonl_export.py --dir docs --recursive --json -o records.jsonl

与 chunk 子命令的差异：jsonl 导出按标题切分的「记录」
（id/path/heading/heading_path/level/text/line_start/line_end），默认按 h2 切、
不打包、不做 overlap；chunk 输出 RAG 分块（id/text/heading_path/char_start/
char_end/token_count/oversize），会按 max_chars 打包并支持 overlap。
"""
import argparse
import importlib.util
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.abspath(os.path.join(HERE, "..", "src"))
if os.path.isdir(_SRC) and _SRC not in sys.path:
    sys.path.insert(0, _SRC)
from omni_md_toolkit import chunking  # noqa: E402
from omni_md_toolkit.chunking import chunk_markdown  # noqa: E402


class JsonlExportError(Exception):
    """可预期的输入/依赖/参数错误（转为干净中文报错，不直出 traceback）。"""


def _load_toc_md():
    """按独立脚本方式加载同目录 toc_md.py（复用 base_slug / Slugger）。"""
    path = os.path.join(HERE, "toc_md.py")
    if os.path.isfile(path):
        spec = importlib.util.spec_from_file_location("omdt_jsonl_toc_md", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    raise JsonlExportError("缺少依赖脚本 scripts/toc_md.py，无法生成稳定 slug")


def _load_frontmatter():
    """按独立脚本方式加载同目录 frontmatter.py（w40 前置依赖）。"""
    path = os.path.join(HERE, "frontmatter.py")
    if not os.path.isfile(path):
        raise JsonlExportError(
            "--include-frontmatter 需要依赖 scripts/frontmatter.py（w40 lane），"
            "当前仓库中不存在该脚本，请先合并/安装 w40 的 frontmatter 后再使用"
        )
    spec = importlib.util.spec_from_file_location("omdt_jsonl_frontmatter", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read_frontmatter_meta(frontmatter_mod, file_path):
    try:
        doc = frontmatter_mod.read_document(file_path)
        split, parsed, errors = frontmatter_mod.load_parsed(doc)
    except frontmatter_mod.FrontmatterError as exc:
        raise JsonlExportError(str(exc)) from exc
    if errors:
        raise JsonlExportError(
            "frontmatter 解析失败 %s：%s" % (file_path, "；".join(errors))
        )
    if not split.get("has_frontmatter"):
        return {}
    return dict(parsed.get("data") or {})


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as fh:
            return fh.read()
    except FileNotFoundError as exc:
        raise JsonlExportError("输入文件不存在：%s" % path) from exc
    except IsADirectoryError as exc:
        raise JsonlExportError("输入路径是目录，不是 Markdown 文件：%s" % path) from exc
    except UnicodeDecodeError as exc:
        raise JsonlExportError("输入文件不是合法的 UTF-8 文本：%s" % path) from exc
    except OSError as exc:
        raise JsonlExportError("无法读取输入文件 %s：%s" % (path, exc)) from exc


def _line_no(text, offset):
    if offset <= 0:
        return 1
    return text.count("\n", 0, min(offset, len(text))) + 1


def _heading_for_chunk(chunk, headings, split_level):
    """定位该记录所属的标题（level/title/heading_path）。

    以 split_level 的标题为段边界；段内嵌套的更深标题不作为记录 heading。
    无 split_level 标题时退回 chunking 给出的 heading_path。
    """
    if not headings:
        return "", 0, []
    candidates = [h for h in headings if h[0] == split_level]
    if candidates:
        chosen = None
        for head in candidates:
            if head[2] <= chunk.char_start:
                chosen = head
        if chosen is None:
            chosen = candidates[0]
        return chosen[1], chosen[0], chosen[3]
    if not chunk.heading_path:
        return "", 0, []
    title = chunk.heading_path[-1]
    chosen = None
    for head in headings:
        if head[2] <= chunk.char_start and head[1] == title:
            chosen = head
    if chosen is None:
        for head in headings:
            if head[1] == title:
                chosen = head
                break
    if chosen is not None:
        return chosen[1], chosen[0], chosen[3]
    return title, 0, list(chunk.heading_path)


def build_records(text, path_label, split_level=2, max_chars=None, min_chars=0,
                  meta=None, toc_mod=None, include_meta=False):
    """把一篇 Markdown 文本切为记录列表；返回 (records, skipped)。"""
    if min_chars < 0:
        raise JsonlExportError("--min-chars 不能为负数")
    if max_chars is not None and max_chars <= 0:
        raise JsonlExportError("--max-chars 必须为正整数")
    if not 1 <= split_level <= 6:
        raise JsonlExportError("--split 只支持 h1 / h2 / h3")
    if not text or not text.strip():
        return [], 1

    if toc_mod is None:
        toc_mod = _load_toc_md()
    limit = max_chars if max_chars is not None else max(len(text) + 1, 1)
    try:
        chunks = chunk_markdown(
            text,
            strategy="heading",
            max_chars=limit,
            overlap_chars=0,
            keep_tables=True,
            keep_code=True,
            boundary_levels=(split_level,),
        )
    except ValueError as exc:
        raise JsonlExportError(str(exc)) from exc

    headings = chunking.iter_headings(text)
    slugger = toc_mod.Slugger()
    records = []
    skipped = 0
    for chunk in chunks:
        stripped = chunk.text.strip()
        if not stripped or len(stripped) < min_chars:
            skipped += 1
            continue
        heading, level, heading_path = _heading_for_chunk(chunk, headings, split_level)
        slug = slugger.slug(heading)
        line_start = _line_no(text, chunk.char_start)
        line_end = _line_no(text, max(chunk.char_start, chunk.char_end - 1))
        row = {
            "id": "%s#%s" % (path_label, slug),
            "path": path_label,
            "heading": heading,
            "heading_path": heading_path,
            "level": level,
            "text": chunk.text,
            "line_start": line_start,
            "line_end": line_end,
        }
        if include_meta:
            row["meta"] = dict(meta or {})
        records.append(row)
    return records, skipped


def _collect_files(input_path, dir_path, recursive):
    if input_path and dir_path:
        raise JsonlExportError("请只传一个输入：位置参数 FILE 或 --dir DIR")
    if not input_path and not dir_path:
        raise JsonlExportError("缺少输入：请提供 FILE 或 --dir DIR")
    targets = []
    if input_path:
        if not os.path.exists(input_path):
            raise JsonlExportError("输入文件不存在：%s" % input_path)
        if not os.path.isfile(input_path):
            raise JsonlExportError("输入路径不是文件：%s" % input_path)
        return [(input_path, input_path)]
    if not os.path.exists(dir_path):
        raise JsonlExportError("输入目录不存在：%s" % dir_path)
    if not os.path.isdir(dir_path):
        raise JsonlExportError("输入路径不是目录：%s" % dir_path)
    for root, dirs, files in os.walk(dir_path):
        dirs.sort()
        depth_rel = os.path.relpath(root, dir_path)
        if not recursive and depth_rel not in (".", ""):
            dirs[:] = []
            continue
        for name in sorted(files):
            if not name.lower().endswith((".md", ".markdown")):
                continue
            full = os.path.join(root, name)
            rel = os.path.relpath(full, dir_path).replace(os.sep, "/")
            targets.append((full, rel))
    return targets


def build_parser():
    p = argparse.ArgumentParser(
        prog="jsonl",
        description="Markdown 按标题切段并导出 JSONL 记录（供 RAG / 导入器消费）",
    )
    p.add_argument("input", nargs="?", default=None, help="输入 Markdown 文件")
    p.add_argument("--dir", dest="dir_path", default=None, help="输入目录（默认只扫顶层 .md）")
    p.add_argument("-r", "--recursive", action="store_true", help="递归扫描 --dir 子目录")
    p.add_argument("-o", "--output", default=None, help="输出 JSONL 路径（缺省打印到 stdout）")
    p.add_argument("--split", default="h2", choices=["h1", "h2", "h3"],
                   help="按该级标题切段（默认 h2）")
    p.add_argument("--max-chars", type=int, default=None,
                   help="超长段再按段落切的上限字符数（默认不切，不切代码块）")
    p.add_argument("--min-chars", type=int, default=0, help="过滤长度小于 N 的空段/短段（默认 0）")
    p.add_argument("--include-frontmatter", action="store_true",
                   help="把 frontmatter 合并进每条记录的 meta 字段（依赖 scripts/frontmatter.py）")
    p.add_argument("--json", action="store_true",
                   help="输出统计 {files, records, skipped}；记录写到 -o")
    return p


def _write_text(path, content):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.json and not args.output:
            raise JsonlExportError("使用 --json 时需要用 -o 指定记录输出 JSONL 文件")
        toc_mod = _load_toc_md()
        frontmatter_mod = _load_frontmatter() if args.include_frontmatter else None
        targets = _collect_files(args.input, args.dir_path, args.recursive)
        split_level = int(args.split[1:])

        all_records = []
        skipped_total = 0
        files_count = 0
        for file_path, path_label in targets:
            files_count += 1
            text = _read_text(file_path)
            meta = {}
            if frontmatter_mod is not None:
                meta = _read_frontmatter_meta(frontmatter_mod, file_path)
            records, skipped = build_records(
                text,
                path_label,
                split_level=split_level,
                max_chars=args.max_chars,
                min_chars=args.min_chars,
                meta=meta,
                toc_mod=toc_mod,
                include_meta=bool(args.include_frontmatter),
            )
            all_records.extend(records)
            skipped_total += skipped

        jsonl = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in all_records)
        if args.output:
            try:
                _write_text(args.output, jsonl)
            except OSError as exc:
                raise JsonlExportError("无法写入输出文件：%s" % exc) from exc
        else:
            sys.stdout.write(jsonl)

        if args.json:
            stats = {
                "files": files_count,
                "records": len(all_records),
                "skipped": skipped_total,
            }
            sys.stdout.write(json.dumps(stats, ensure_ascii=False) + "\n")
        elif args.output:
            print("已输出 %d 条记录 -> %s" % (len(all_records), args.output))
        return 0
    except JsonlExportError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
