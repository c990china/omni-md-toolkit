# -*- coding: utf-8 -*-
"""Markdown 文档站点地图与导航树生成（纯标准库）。

扫描一个 Markdown 文档目录，生成站点地图 ``sitemap.xml`` 与结构化导航 ``nav.json``
（标题树、相对链接、文档元数据摘要），供静态文档站与 RAG 语料索引使用。

与 ``toc_md.py`` / ``split_md.py --index`` 的区别：两者只处理**单文件**目录/索引；
本脚本是**目录级**站点地图导出，不修改任何输入 ``.md`` 文件。

用法：
  python scripts/site_map.py "docs"                          # 输出到 docs/_site_map
  python scripts/site_map.py "docs" --out ./site --base-url https://example.com/docs/
  python scripts/site_map.py "docs" --out - --json           # 只向 stdout 输出单行 JSON
  python scripts/site_map.py "docs" --no-recursive --exclude "drafts/*" --depth 2
"""
import argparse
import fnmatch
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
MD_SUFFIXES = (".md", ".markdown")

HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t]*$")
OPEN_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
CLOSE_FENCE_RE = re.compile(r"^\s*([`~]{3,})\s*$")
LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")


def iter_headings(lines):
    """返回 [(level, text)]；忽略围栏代码块内部的 ``#``。"""
    out = []
    fence_char = None
    fence_len = 0
    for line in lines:
        if fence_char is not None:
            m = CLOSE_FENCE_RE.match(line)
            if m and m.group(1)[0] == fence_char and len(m.group(1)) >= fence_len:
                fence_char = None
            continue
        m = OPEN_FENCE_RE.match(line)
        if m:
            fence_char = m.group(1)[0]
            fence_len = len(m.group(1))
            continue
        m = HEADING_RE.match(line)
        if not m:
            continue
        text = re.sub(r"[ \t]+#+[ \t]*$", "", m.group(2)).strip()
        if text:
            out.append((len(m.group(1)), strip_inline(text)))
    return out


def strip_inline(text):
    """去掉标题里的常见行内 Markdown 标记（链接 / 行内代码 / 强调）。"""
    text = LINK_RE.sub(r"\1", text)
    text = text.replace("`", "")
    text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    text = re.sub(r"~~(.+?)~~", r"\1", text)
    return text.strip()


def base_slug(text):
    """GitHub 风格锚点：小写、去标点、空格转连字符，保留中文/字母/数字/-/_。"""
    chars = []
    for ch in text.strip().lower():
        if ch.isspace():
            chars.append("-")
        elif ch.isalnum() or ch in "-_":
            chars.append(ch)
    return "".join(chars) or "section"


class Slugger:
    """重复标题追加 -1 / -2 …；slug 在同一文档内保证唯一。"""

    def __init__(self):
        self._seen = {}

    def slug(self, text):
        base = base_slug(text)
        slug = base
        if slug in self._seen:
            idx = self._seen[base]
            while slug in self._seen:
                idx += 1
                slug = "%s-%d" % (base, idx)
            self._seen[base] = idx
        self._seen[slug] = self._seen.get(slug, 0)
        return slug


def normalize_base_url(url):
    if url is None:
        return None
    url = url.strip()
    if not url:
        return None
    return url.rstrip("/")


def is_excluded(rel_posix, patterns):
    for pattern in patterns:
        pat = pattern.replace("\\", "/")
        if fnmatch.fnmatchcase(rel_posix, pat):
            return True
    return False


def collect_docs(root, recursive, excludes):
    """按相对路径字典序返回 [(相对路径 posix, Path)]。"""
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        dirnames[:] = sorted(
            d for d in dirnames
            if not d.startswith("_")
            and d != ".git"
            and not is_excluded((rel_dir / d).as_posix(), excludes)
        )
        if not recursive:
            dirnames[:] = []
        for name in filenames:
            if not name.lower().endswith(MD_SUFFIXES):
                continue
            rel = rel_dir / name
            rel_posix = rel.as_posix()
            if is_excluded(rel_posix, excludes):
                continue
            found.append((rel_posix, Path(dirpath) / name))
    found.sort(key=lambda item: item[0])
    return found


def doc_url(rel_posix, base_url):
    encoded = quote(rel_posix, safe="/")
    if base_url:
        return base_url + "/" + encoded
    return encoded


def parse_doc(rel_posix, path, base_url, depth):
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        text = ""
    headings = [(lvl, txt) for lvl, txt in iter_headings(text.splitlines()) if lvl <= depth]
    title = None
    for lvl, txt in headings:
        if lvl == 1 and txt:
            title = txt
            break
    if not title:
        title = path.stem
    slugger = Slugger()
    heading_objs = []
    for lvl, txt in headings:
        heading_objs.append({"level": lvl, "text": txt, "slug": slugger.slug(txt)})
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    lastmod = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")
    return {
        "path": rel_posix,
        "url": doc_url(rel_posix, base_url),
        "title": title,
        "lastmod": lastmod,
        "headings": heading_objs,
    }


def build_sitemap(docs, base_url):
    root = ET.Element("urlset", {"xmlns": SITEMAP_NS})
    for doc in docs:
        url_el = ET.SubElement(root, "url")
        ET.SubElement(url_el, "loc").text = doc["url"]
        ET.SubElement(url_el, "lastmod").text = doc["lastmod"]
    body = ET.tostring(root, encoding="unicode")
    lines = ['<?xml version="1.0" encoding="UTF-8"?>']
    if base_url is None:
        lines.append("<!-- 未提供 base_url：loc 使用相对路径 -->")
    lines.append(body)
    return "\n".join(lines) + "\n"


def build_nav(docs, base_url):
    return {
        "base_url": base_url,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(docs),
        "docs": docs,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="site_map",
        description="扫描 Markdown 文档目录，生成站点地图 sitemap.xml 与导航 nav.json（纯标准库）。",
    )
    parser.add_argument("directory", help="Markdown 文档目录")
    parser.add_argument("--out", help="输出目录（默认 <DIR>/_site_map；传 - 只向 stdout 输出 JSON）")
    parser.add_argument("--base-url", help="站点根 URL，用于拼接绝对链接")
    parser.add_argument("--depth", type=int, default=3, help="最大标题层级，1-6（默认 3）")
    parser.add_argument("--recursive", dest="recursive", action="store_true", default=True,
                        help="递归扫描子目录（默认开启）")
    parser.add_argument("--no-recursive", dest="recursive", action="store_false",
                        help="只扫描当前目录")
    parser.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                        help="排除匹配的相对路径 glob，可重复")
    parser.add_argument("--json", action="store_true", help="stdout 输出单行 JSON")
    args = parser.parse_args(argv)

    if not 1 <= args.depth <= 6:
        print("错误：--depth 必须在 1 到 6 之间", file=sys.stderr)
        return 1

    root = Path(args.directory)
    if not root.exists():
        print("错误：目录不存在：%s" % args.directory, file=sys.stderr)
        return 1
    if not root.is_dir():
        print("错误：输入路径不是目录：%s" % args.directory, file=sys.stderr)
        return 1

    base_url = normalize_base_url(args.base_url)
    collected = collect_docs(root, args.recursive, args.exclude)
    if not collected:
        print("错误：目录中没有找到 Markdown 文件：%s" % args.directory, file=sys.stderr)
        return 1

    docs = [parse_doc(rel, path, base_url, args.depth) for rel, path in collected]
    nav = build_nav(docs, base_url)
    sitemap_xml = build_sitemap(docs, base_url)

    if args.out == "-":
        sys.stdout.write(json.dumps(nav, ensure_ascii=False) + "\n")
        return 0

    out_dir = Path(args.out) if args.out else root / "_site_map"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "sitemap.xml").write_text(sitemap_xml, encoding="utf-8")
        (out_dir / "nav.json").write_text(
            json.dumps(nav, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        print("错误：写入产物失败：%s（%s）" % (out_dir, exc), file=sys.stderr)
        return 1

    if args.json:
        sys.stdout.write(json.dumps(nav, ensure_ascii=False) + "\n")
    else:
        print("已生成站点地图：%d 篇文档" % nav["count"])
        print("  sitemap: %s" % (out_dir / "sitemap.xml"))
        print("  nav:     %s" % (out_dir / "nav.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
