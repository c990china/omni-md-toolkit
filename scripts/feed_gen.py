# -*- coding: utf-8 -*-
"""扫描 Markdown 目录，按 frontmatter 元数据生成 RSS 2.0 / Atom 1.0 订阅源（纯标准库）。

与 ``site_map`` / ``frontmatter`` / ``meta_extract`` 的边界：
  - 只生成订阅源（RSS 2.0 / Atom 1.0），不做 sitemap 协议、不生成 nav.json、不建标题树；
  - 只自行解析简单 YAML 子集（不 import frontmatter.py），只抽本订阅源所需字段。

用法：
  python scripts/feed_gen.py "docs"                          # 生成 docs/_feed_gen/{rss,atom}.xml
  python scripts/feed_gen.py "docs" --format rss --out -     # 单一格式输出到 stdout
  python scripts/feed_gen.py "docs" --base-url https://example.com --json
  python scripts/feed_gen.py "docs" --format rss --check rss.xml
"""
import argparse
import datetime as _dt
import fnmatch
import html
import json
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import format_datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
ATOM_NS = "http://www.w3.org/2005/Atom"
ET.register_namespace("content", CONTENT_NS)

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_H1_RE = re.compile(r"^#\s+(.+?)\s*#*\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ISO_DT_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?$",
    re.IGNORECASE,
)


class FeedError(Exception):
    """可预期错误：中文提示后以非零退出码结束。"""


class FrontmatterError(Exception):
    """frontmatter 语法非法，降级为无 frontmatter。"""


def _warn(msg):
    sys.stderr.write("[警告] " + msg + "\n")


def _xml_safe(value):
    return _ILLEGAL_XML_RE.sub("", str(value))


# ---------------------------------------------------------------- frontmatter

def _parse_scalar(raw):
    s = raw.strip()
    if s == "":
        return ""
    if s[0] == '"':
        if len(s) < 2 or s[-1] != '"':
            raise FrontmatterError("引号未闭合：" + s)
        out = []
        i = 1
        while i < len(s) - 1:
            ch = s[i]
            if ch == "\\" and i + 1 < len(s) - 1:
                nxt = s[i + 1]
                mapping = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
                out.append(mapping.get(nxt, nxt))
                i += 2
                continue
            if ch == '"':
                raise FrontmatterError("引号未闭合：" + s)
            out.append(ch)
            i += 1
        return "".join(out)
    if s[0] == "'":
        if len(s) < 2 or s[-1] != "'":
            raise FrontmatterError("引号未闭合：" + s)
        inner = s[1:-1]
        if "'" in inner.replace("''", ""):
            raise FrontmatterError("引号未闭合：" + s)
        return inner.replace("''", "'")
    if s[0] == "[":
        if s[-1] != "]":
            raise FrontmatterError("列表括号未闭合：" + s)
        inner = s[1:-1].strip()
        if not inner:
            return []
        parts = []
        buf = []
        quote = None
        depth = 0
        for ch in inner:
            if quote:
                buf.append(ch)
                if ch == quote:
                    quote = None
                continue
            if ch in "\"'":
                quote = ch
                buf.append(ch)
            elif ch == "[":
                depth += 1
                buf.append(ch)
            elif ch == "]":
                depth -= 1
                buf.append(ch)
            elif ch == "," and depth == 0:
                parts.append("".join(buf).strip())
                buf = []
            else:
                buf.append(ch)
        if quote:
            raise FrontmatterError("列表引号未闭合：" + s)
        parts.append("".join(buf).strip())
        return [_parse_scalar(p) for p in parts if p != ""]
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if re.match(r"^-?\d+$", s):
        return int(s)
    if re.match(r"^-?\d+\.\d+$", s):
        return float(s)
    return s


def parse_frontmatter(text):
    """解析文档开头的 ``---`` frontmatter，返回 (dict, body)。语法非法抛 FrontmatterError。"""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        raise FrontmatterError("frontmatter 缺少结束分隔线 ---")
    data = {}
    current = None
    for line in lines[1:end]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped == "-" or stripped.startswith("- "):
            if current is None:
                raise FrontmatterError("列表项缺少所属键：" + stripped)
            if not isinstance(data.get(current), list):
                data[current] = []
            data[current].append(_parse_scalar(stripped[1:].strip()))
            continue
        if ":" not in line:
            raise FrontmatterError("无法解析的行：" + stripped)
        key, val = line.split(":", 1)
        key = key.strip()
        if not key:
            raise FrontmatterError("键名为空：" + stripped)
        current = key.lower()
        data[current] = _parse_scalar(val)
    body = "\n".join(lines[end + 1:])
    return data, body


def _as_text(value):
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(_as_text(v) for v in value if _as_text(v))
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip()


# ---------------------------------------------------------------- 元数据回退

def _iter_unfenced(body):
    in_fence = False
    fence_char = None
    for line in body.split("\n"):
        m = _FENCE_RE.match(line)
        if m:
            ch = m.group(1)[0]
            if not in_fence:
                in_fence = True
                fence_char = ch
            elif ch == fence_char:
                in_fence = False
            continue
        if not in_fence:
            yield line


def find_first_h1(body):
    for line in _iter_unfenced(body):
        m = _H1_RE.match(line)
        if m:
            return m.group(1).strip()
    return None


def first_paragraph(body):
    collected = []
    for line in _iter_unfenced(body):
        s = line.strip()
        if not s:
            if collected:
                break
            continue
        if s.startswith("#") or s.startswith(">") or s.startswith("|") or _UL_RE.match(line) or _OL_RE.match(line):
            if collected:
                break
            continue
        collected.append(s)
    text = re.sub(r"\s+", " ", " ".join(collected)).strip()
    return text[:200]


def parse_datetime(value):
    """解析 YYYY-MM-DD / ISO 日期时间（Z 或时区偏移），返回 UTC aware datetime 或 None。"""
    if value is None:
        return None
    s = str(value).strip().strip("\"'")
    if not s:
        return None
    m = _ISO_DATE_RE.match(s)
    try:
        if m:
            return _dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                                tzinfo=_dt.timezone.utc)
        m = _ISO_DT_RE.match(s)
        if not m:
            return None
        tz = _dt.timezone.utc
        tzs = m.group(7)
        if tzs and tzs.upper() != "Z":
            sign = 1 if tzs[0] == "+" else -1
            body = tzs[1:].replace(":", "")
            tz = _dt.timezone(sign * _dt.timedelta(hours=int(body[:2]), minutes=int(body[2:4])))
        dt = _dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                          int(m.group(4)), int(m.group(5)), int(m.group(6) or 0),
                          tzinfo=tz)
        return dt.astimezone(_dt.timezone.utc)
    except ValueError:
        return None


def format_rfc822(dt):
    return format_datetime(dt.astimezone(_dt.timezone.utc))


def format_rfc3339(dt):
    return dt.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def extract_tags(fm):
    raw = fm.get("tags")
    if raw is None or raw == "" or raw == []:
        raw = fm.get("categories")
    if raw is None:
        return []
    if isinstance(raw, list):
        return [_as_text(x) for x in raw if _as_text(x)]
    s = _as_text(raw)
    if not s:
        return []
    return [p.strip() for p in s.split(",") if p.strip()]


# ---------------------------------------------------------------- 最小安全 Markdown → HTML

def _inline_md(text):
    placeholders = []

    def stash_code(m):
        placeholders.append("<code>" + html.escape(m.group(1), quote=True) + "</code>")
        return "\x01" + str(len(placeholders) - 1) + "\x01"

    text = re.sub(r"`([^`]+)`", stash_code, text)
    text = html.escape(text, quote=True)

    def link_repl(m):
        label = m.group(1)
        url = m.group(2).strip()
        low = url.lower()
        if low.startswith("javascript:") or low.startswith("data:"):
            return label
        return '<a href="' + url + '">' + label + "</a>"

    text = re.sub(r"\[([^\[\]]+)\]\(([^)]+)\)", link_repl, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)

    def unstash(m):
        return placeholders[int(m.group(1))]

    return re.sub(r"\x01(\d+)\x01", unstash, text)


def render_markdown(body):
    """最小安全 Markdown 子集转 HTML：标题、段落、列表、围栏代码、行内强调/代码/链接。"""
    out = []
    para = []
    list_type = None
    list_items = []
    fence_lines = None

    def flush_para():
        if para:
            out.append("<p>" + _inline_md(" ".join(para)) + "</p>")
            para.clear()

    def flush_list():
        nonlocal list_type, list_items
        if list_items:
            tag = "ul" if list_type == "ul" else "ol"
            out.append("<" + tag + ">" + "".join("<li>" + _inline_md(x) + "</li>" for x in list_items)
                       + "</" + tag + ">")
            list_items = []
            list_type = None

    for line in body.split("\n"):
        fm = _FENCE_RE.match(line)
        if fence_lines is not None:
            if fm:
                code = html.escape("\n".join(fence_lines), quote=True)
                out.append("<pre><code>" + code + "</code></pre>")
                fence_lines = None
            else:
                fence_lines.append(line)
            continue
        if fm:
            flush_para()
            flush_list()
            fence_lines = []
            continue
        m = _HEADING_RE.match(line)
        if m:
            flush_para()
            flush_list()
            level = len(m.group(1))
            out.append("<h" + str(level) + ">" + _inline_md(m.group(2)) + "</h" + str(level) + ">")
            continue
        mu = _UL_RE.match(line)
        mo = _OL_RE.match(line)
        if mu or mo:
            flush_para()
            want = "ul" if mu else "ol"
            if list_type is not None and list_type != want:
                flush_list()
            list_type = want
            list_items.append((mu or mo).group(1))
            continue
        if not line.strip():
            flush_para()
            flush_list()
            continue
        flush_list()
        para.append(line.strip())
    flush_para()
    flush_list()
    if fence_lines is not None:
        code = html.escape("\n".join(fence_lines), quote=True)
        out.append("<pre><code>" + code + "</code></pre>")
    return "\n".join(out)


# ---------------------------------------------------------------- 文件扫描与条目

def collect_files(root, exts, recursive, ignores):
    iterator = root.rglob("*") if recursive else root.iterdir()
    files = []
    for p in iterator:
        if not p.is_file():
            continue
        if p.suffix.lower() not in exts:
            continue
        rel = p.relative_to(root).as_posix()
        if _is_ignored(rel, p.name, ignores):
            continue
        files.append((rel, p))
    files.sort(key=lambda pair: pair[0])
    return files


def _is_ignored(rel, name, ignores):
    for pat in ignores:
        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(name, pat):
            return True
    return False


def _unique_guid(candidate, rel, seen):
    if candidate not in seen:
        seen.add(candidate)
        return candidate
    base = candidate + "#" + urllib.parse.quote(rel, safe="/")
    if base not in seen:
        seen.add(base)
        return base
    idx = 2
    while True:
        alt = base + "-" + str(idx)
        if alt not in seen:
            seen.add(alt)
            return alt
        idx += 1


def build_item(rel, path, fm, body, base_url, cli_author):
    stem = path.stem
    title = _as_text(fm.get("title"))
    if not title:
        title = find_first_h1(body) or stem

    raw_date = _as_text(fm.get("date")) or _as_text(fm.get("pubdate")) or _as_text(fm.get("updated"))
    dt = parse_datetime(raw_date)
    if raw_date and dt is None:
        _warn(f"{rel}：日期格式非法（{raw_date}），回退文件修改时间。")
    if dt is None:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0
        dt = _dt.datetime.fromtimestamp(mtime, tz=_dt.timezone.utc)
    raw_updated = _as_text(fm.get("updated"))
    dt_updated = parse_datetime(raw_updated) or dt

    author = _as_text(fm.get("author")) or _as_text(fm.get("authors"))
    if not author:
        author = cli_author.strip()
    if not author:
        author = "未知作者"

    description = _as_text(fm.get("description")) or _as_text(fm.get("summary"))
    if not description:
        description = first_paragraph(body)

    tags = extract_tags(fm)
    encoded_rel = urllib.parse.quote(rel, safe="/")
    link = _as_text(fm.get("link"))
    if not link:
        if base_url:
            link = base_url + "/" + encoded_rel
        else:
            link = encoded_rel
    guid = _as_text(fm.get("guid"))
    if not guid:
        guid = link if base_url else "urn:feed_gen:" + encoded_rel

    return {
        "rel": rel,
        "title": title,
        "dt": dt,
        "dt_updated": dt_updated,
        "author": author,
        "description": description,
        "tags": tags,
        "link": link,
        "guid_raw": guid,
        "content_html": render_markdown(body),
    }


# ---------------------------------------------------------------- XML 生成

def build_feed_title(args, directory):
    if args.title.strip():
        return args.title.strip()
    name = Path(directory).resolve().name or "Markdown"
    return name + " 订阅源"


def build_feed_description(args):
    if args.description.strip():
        return args.description.strip()
    return "由 omni-md-toolkit feed_gen 生成的 Markdown 订阅源"


def _append_categories(parent, tags):
    for tag in tags:
        ET.SubElement(parent, "category").text = _xml_safe(tag)


def build_rss(items, feed, base_url, include_content):
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = _xml_safe(feed["title"])
    ET.SubElement(channel, "link").text = _xml_safe(feed["link"])
    ET.SubElement(channel, "description").text = _xml_safe(feed["description"])
    ET.SubElement(channel, "language").text = _xml_safe(feed["language"])
    ET.SubElement(channel, "lastBuildDate").text = format_rfc822(feed["updated"])
    for it in items:
        node = ET.SubElement(channel, "item")
        ET.SubElement(node, "title").text = _xml_safe(it["title"])
        ET.SubElement(node, "link").text = _xml_safe(it["link"])
        guid = ET.SubElement(node, "guid", {"isPermaLink": "false"})
        guid.text = _xml_safe(it["guid"])
        ET.SubElement(node, "pubDate").text = format_rfc822(it["dt"])
        ET.SubElement(node, "description").text = _xml_safe(it["description"])
        _append_categories(node, it["tags"])
        ET.SubElement(node, "author").text = _xml_safe(it["author"])
        if include_content:
            enc = ET.SubElement(node, "{" + CONTENT_NS + "}encoded")
            enc.text = _xml_safe(it["content_html"])
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def build_atom(items, feed, base_url):
    ET.register_namespace("", ATOM_NS)

    def q(tag):
        return "{" + ATOM_NS + "}" + tag

    root = ET.Element(q("feed"))
    feed_id = base_url + "/" if base_url else "urn:omni-md-toolkit:feed"
    ET.SubElement(root, q("id")).text = _xml_safe(feed_id)
    ET.SubElement(root, q("title")).text = _xml_safe(feed["title"])
    ET.SubElement(root, q("subtitle")).text = _xml_safe(feed["description"])
    ET.SubElement(root, q("updated")).text = format_rfc3339(feed["updated"])
    author = ET.SubElement(root, q("author"))
    ET.SubElement(author, q("name")).text = _xml_safe(feed["author"])
    self_href = (base_url + "/atom.xml") if base_url else "atom.xml"
    alt_href = base_url if base_url else "."
    ET.SubElement(root, q("link"), {"rel": "self", "href": _xml_safe(self_href)})
    ET.SubElement(root, q("link"), {"rel": "alternate", "href": _xml_safe(alt_href)})
    for it in items:
        entry = ET.SubElement(root, q("entry"))
        ET.SubElement(entry, q("id")).text = _xml_safe(it["guid"])
        ET.SubElement(entry, q("title")).text = _xml_safe(it["title"])
        ET.SubElement(entry, q("updated")).text = format_rfc3339(it["dt_updated"])
        ET.SubElement(entry, q("published")).text = format_rfc3339(it["dt"])
        ET.SubElement(entry, q("summary")).text = _xml_safe(it["description"])
        content = ET.SubElement(entry, q("content"), {"type": "html"})
        content.text = _xml_safe(it["content_html"])
        for tag in it["tags"]:
            ET.SubElement(entry, q("category"), {"term": _xml_safe(tag)})
        a = ET.SubElement(entry, q("author"))
        ET.SubElement(a, q("name")).text = _xml_safe(it["author"])
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


# ---------------------------------------------------------------- 输出路径

def _resolve_destination(out_arg, fmt, directory):
    """返回 ("stdout", None) 或 ("dir", Path) 或 ("file", Path)。"""
    if out_arg == "-":
        return "stdout", None
    if out_arg is None:
        return "dir", Path(directory) / "_feed_gen"
    p = Path(out_arg)
    if p.exists():
        if p.is_file():
            raise FeedError("--out 指向已存在的普通文件：%s（请给目录或不存在的新文件路径）" % p)
        return "dir", p
    if fmt == "both" or p.suffix.lower() not in (".xml", ".rss", ".atom"):
        return "dir", p
    return "file", p


def _render_outputs(fmt, items, feed, base_url, include_content):
    outputs = {}
    if fmt in ("rss", "both"):
        outputs["rss"] = build_rss(items, feed, base_url, include_content)
    if fmt in ("atom", "both"):
        outputs["atom"] = build_atom(items, feed, base_url)
    return outputs


def _write_outputs(dest_kind, dest_path, fmt, outputs):
    generated = []
    if dest_kind == "stdout":
        key = "rss" if fmt == "rss" else "atom"
        sys.stdout.write(outputs[key].decode("utf-8"))
        sys.stdout.flush()
        generated.append("-")
        return generated
    if dest_kind == "file":
        key = "rss" if fmt == "rss" else "atom"
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if dest_path.exists() and dest_path.is_dir():
            raise FeedError("--out 不能是目录：%s" % dest_path)
        dest_path.write_bytes(outputs[key])
        generated.append(str(dest_path))
        return generated
    dest_path.mkdir(parents=True, exist_ok=True)
    for key in ("rss", "atom"):
        if key not in outputs:
            continue
        target = dest_path / (key + ".xml")
        target.write_bytes(outputs[key])
        generated.append(str(target))
    return generated


# ---------------------------------------------------------------- 主流程

def build_parser():
    p = argparse.ArgumentParser(
        prog="feed_gen.py",
        description="扫描 Markdown 目录，按 frontmatter 元数据生成 RSS 2.0 / Atom 1.0 订阅源（纯标准库）",
    )
    p.add_argument("directory", metavar="DIR", help="Markdown 目录")
    p.add_argument("--format", default="both", help="输出格式：rss / atom / both（默认 both）")
    p.add_argument("--out", "-o", dest="out", default=None,
                   help="输出文件或目录（默认 <DIR>/_feed_gen；- 表示 stdout）")
    p.add_argument("--base-url", default="", help="拼接条目链接的基础 URL")
    p.add_argument("--title", default="", help="订阅源标题")
    p.add_argument("--description", default="", help="订阅源描述")
    p.add_argument("--language", default="zh-CN", help="RSS 语言（默认 zh-CN）")
    p.add_argument("--author", default="", help="条目缺省作者")
    p.add_argument("--ext", default=".md,.markdown", help="Markdown 扩展名，逗号分隔（默认 .md,.markdown）")
    p.add_argument("--recursive", action=argparse.BooleanOptionalAction, default=True,
                   help="递归扫描子目录（默认开，--no-recursive 关闭）")
    p.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                   help="忽略匹配 GLOB 的相对路径（可多次指定）")
    p.add_argument("--limit", type=int, default=0, help="最多输出 N 条（0 不限）")
    p.add_argument("--sort", default="date", choices=["date", "path"], help="排序：date 降序 / path 升序")
    p.add_argument("--include-content", action="store_true", help="RSS 条目附 content:encoded 正文 HTML")
    p.add_argument("--check", default=None, metavar="FILE", help="只读校验：与 FILE 逐字节比较")
    p.add_argument("--json", action="store_true", help="stdout 输出单行 JSON 摘要")
    return p


def run(args):
    fmt = args.format.strip().lower()
    if fmt not in ("rss", "atom", "both"):
        raise FeedError("--format 非法：%s（仅支持 rss / atom / both）" % args.format)
    if args.limit < 0:
        raise FeedError("--limit 不能为负数：%d" % args.limit)
    if args.out == "-" and fmt == "both":
        raise FeedError("--out - 与 --format both 冲突：输出到 stdout 时只能选单一格式（rss 或 atom）")
    if args.check is not None and args.out is not None:
        raise FeedError("--check 与 --out / -o 互斥")
    if args.check is not None and fmt == "both":
        raise FeedError("--check 需要单一 --format（rss 或 atom）")

    directory = Path(args.directory)
    if not directory.exists():
        raise FeedError("目录不存在：%s" % directory)
    if not directory.is_dir():
        raise FeedError("DIR 不是目录：%s" % directory)

    if args.check is not None:
        check_path = Path(args.check)
        if not check_path.exists():
            raise FeedError("--check 指定的文件不存在：%s" % check_path)
        if not check_path.is_file():
            raise FeedError("--check 指定的路径不是文件：%s" % check_path)

    exts = set()
    for part in args.ext.split(","):
        item = part.strip().lower()
        if not item:
            continue
        if not item.startswith("."):
            item = "." + item
        exts.add(item)
    if not exts:
        raise FeedError("--ext 不能为空")

    files = collect_files(directory, exts, args.recursive, args.ignore)
    if not files:
        raise FeedError("目录中没有匹配的 Markdown 文件：%s" % directory)

    base_url = args.base_url.strip().rstrip("/")
    cli_author = args.author
    items = []
    skipped = 0
    for rel, path in files:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            _warn("%s：读取失败（%s），已跳过。" % (rel, exc))
            skipped += 1
            continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            _warn("%s：不是有效的 UTF-8 编码，已跳过。" % rel)
            skipped += 1
            continue
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        try:
            fm, body = parse_frontmatter(text)
        except FrontmatterError as exc:
            _warn("%s：frontmatter 语法非法（%s），已按无 frontmatter 降级。" % (rel, exc))
            fm, body = {}, text
        items.append(build_item(rel, path, fm, body, base_url, cli_author))

    if not items:
        raise FeedError("没有可生成的 Markdown 条目（全部被跳过或为空）：%s" % directory)

    seen = set()
    for it in items:
        it["guid"] = _unique_guid(it["guid_raw"], it["rel"], seen)

    if args.sort == "date":
        items.sort(key=lambda it: it["rel"])
        items.sort(key=lambda it: it["dt"], reverse=True)
    else:
        items.sort(key=lambda it: it["rel"])

    if args.limit > 0:
        items = items[:args.limit]

    if not base_url:
        sys.stderr.write("[提示] 未提供 --base-url，条目链接使用相对路径。\n")

    feed = {
        "title": build_feed_title(args, directory),
        "description": build_feed_description(args),
        "language": args.language,
        "author": args.author.strip() or "未知作者",
        "link": base_url if base_url else ".",
        "updated": max(it["dt_updated"] for it in items),
    }

    outputs = _render_outputs(fmt, items, feed, base_url, args.include_content)

    if args.check is not None:
        check_path = Path(args.check)
        key = "rss" if fmt == "rss" else "atom"
        expected = check_path.read_bytes()
        matched = expected == outputs[key]
        generated = []
        out_display = str(check_path)
        if args.json:
            payload = {"format": fmt, "generated": generated, "items": len(items), "out": out_display}
            sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        elif matched:
            sys.stderr.write("[OK] 与 %s 一致。\n" % check_path)
        else:
            sys.stderr.write("[不一致] %s 与当前生成内容不同，请重新生成。\n" % check_path)
        return 0 if matched else 1

    dest_kind, dest_path = _resolve_destination(args.out, fmt, directory)
    if dest_kind == "stdout" and args.json:
        generated = ["-"]
    else:
        generated = _write_outputs(dest_kind, dest_path, fmt, outputs)
    out_display = "-" if dest_kind == "stdout" else str(dest_path)

    if args.json:
        payload = {"format": fmt, "generated": generated, "items": len(items), "out": out_display}
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    else:
        sys.stderr.write("[OK] 已生成 %d 条（%s）：%s\n" % (len(items), fmt, ", ".join(generated)))
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except FeedError as exc:
        sys.stderr.write("[错误] " + str(exc) + "\n")
        return 1
    except BrokenPipeError:
        return 1


if __name__ == "__main__":
    sys.exit(main())
