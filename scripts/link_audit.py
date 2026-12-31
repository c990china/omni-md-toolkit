# -*- coding: utf-8 -*-
"""Markdown 链接与资源完整性检查及安全修复（纯标准库，不联网）。

检查单个或目录中所有 Markdown 的行内链接、图片与引用式链接定义：
  - 本地文件存在性（broken_file）
  - 同文件 / 跨文件锚点（broken_anchor，GitHub 风格 slug）
  - 引用式链接 id 未定义（undefined_ref）
  - 外部 http/https 语法（bad_url，不联网；--skip-external 可跳过）
  - 绝对路径 / file:// / 反斜杠 / .. 越界（unsafe_path，警告）

修复（--fix，默认关）只处理可确定的机械问题：
  - 反斜杠归一为 /
  - 百分号编码（%20 等）安全解码后重验本地文件
  - 按磁盘真实文件名修正大小写
无法确定的破损链接绝不臆造修复。

用法：
  python scripts/link_audit.py "a.md"
  python scripts/link_audit.py "docs/" --recursive --check
  python scripts/link_audit.py "docs/" --fix
  python scripts/link_audit.py "a.md" --json --skip-external
"""
import argparse
import codecs
import fnmatch
import json
import os
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ERROR_CODES = {"broken_file", "broken_anchor", "undefined_ref", "bad_url"}
WARNING_CODES = {"unsafe_path"}

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*$")
_FENCE_OPEN_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_REF_DEF_RE = re.compile(r"^ {0,3}\[([^\]\n]+)\]:(.*)$")
_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*):")
_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_ABS_SCHEME_RE = re.compile(r"^https?//", re.I)
_SKIP_SCHEMES = {"ftp", "ftps", "ssh", "git", "svn", "ws", "wss", "irc",
                 "mailto", "tel", "data", "sms", "urn", "news"}
_MARKDOWN_EXTS = (".md", ".markdown")


# ---------------------------------------------------------------- slug 与文本工具

def base_slug(text):
    """GitHub 风格锚点：小写、去标点、空白转连字符，保留中文/字母/数字/-/_。"""
    chars = []
    for ch in text.strip().lower():
        if ch.isspace():
            chars.append("-")
        elif ch.isalnum() or ch in "-_":
            chars.append(ch)
    return "".join(chars)


class Slugger:
    """重复标题追加 -1 / -2 …，与 GitHub 渲染的锚点去重一致。"""

    def __init__(self):
        self._seen = set()

    def slug(self, text):
        base = base_slug(text)
        slug = base
        n = 1
        while slug in self._seen:
            slug = "%s-%d" % (base, n)
            n += 1
        self._seen.add(slug)
        return slug


def is_escaped(s, idx):
    """idx 位置的字符是否被奇数个反斜杠转义。"""
    k = idx - 1
    bs = 0
    while k >= 0 and s[k] == "\\":
        bs += 1
        k -= 1
    return bs % 2 == 1


def find_code_spans(s):
    """返回行内代码 span 列表：(start, end, inner_start, inner_end)。"""
    spans = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == "`" and not is_escaped(s, i):
            j = i
            while j < n and s[j] == "`":
                j += 1
            run = j - i
            k = j
            found = None
            while k < n:
                if s[k] == "`" and not is_escaped(s, k):
                    m = k
                    while m < n and s[m] == "`":
                        m += 1
                    if m - k == run:
                        found = (k, m)
                        break
                    k = m
                else:
                    k += 1
            if found:
                spans.append((i, found[1], j, found[0]))
                i = found[1]
            else:
                i = j
        else:
            i += 1
    return spans


def mask_inline_code(s):
    """把行内代码内容替换为等长空格（保持列偏移不变）。"""
    spans = find_code_spans(s)
    if not spans:
        return s
    chars = list(s)
    for a, b, _ia, _ib in spans:
        for k in range(a, b):
            chars[k] = " "
    return "".join(chars)


def clean_heading_text(text):
    """去掉标题里的行内代码反引号与链接/图片语法，保留可见文字。"""
    spans = find_code_spans(text)
    values = []
    if spans:
        pieces = []
        last = 0
        for idx, (a, b, ia, ib) in enumerate(spans):
            pieces.append(text[last:a])
            pieces.append("\x00%d\x00" % idx)
            values.append(text[ia:ib])
            last = b
        pieces.append(text[last:])
        text = "".join(pieces)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"!\[([^\]]*)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\[[^\]]*\]", r"\1", text)
    for idx, val in enumerate(values):
        text = text.replace("\x00%d\x00" % idx, val)
    return text


def norm_ref_id(text):
    return " ".join(text.strip().lower().split())


# ---------------------------------------------------------------- 文档解析

def split_lines(text):
    """保留行尾风格，返回每行内容（不含换行符）列表。"""
    contents = []
    for line in text.splitlines(keepends=True):
        if line.endswith("\r\n"):
            contents.append(line[:-2])
        elif line.endswith("\n") or line.endswith("\r"):
            contents.append(line[:-1])
        else:
            contents.append(line)
    return contents


def fence_flags(contents):
    flags = []
    fence_char = None
    fence_len = 0
    for content in contents:
        if fence_char is None:
            m = _FENCE_OPEN_RE.match(content)
            if m:
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                flags.append(True)
                continue
            flags.append(False)
        else:
            stripped = content.strip()
            if stripped and set(stripped) == {fence_char} and len(stripped) >= fence_len:
                fence_char = None
            flags.append(True)
    return flags


def find_matching_bracket(s, start):
    """s[start] 是 '[' 之后的位置，返回配对的 ']' 下标；找不到返回 None。"""
    depth = 1
    i = start
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def find_matching_paren(s, start):
    """s[start] 是 '('，返回配对的 ')' 下标；找不到返回 None。"""
    depth = 0
    i = start
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def _rest_is_title(rest):
    rest = rest.lstrip()
    return bool(rest) and rest[0] in "\"'("


def parse_inline_target(line, start, end):
    """解析 `( ... )` 内的 target，返回 (target, span_start, span_end)。"""
    p = start
    while p < end and line[p] in " \t":
        p += 1
    if p >= end:
        return None, p, p
    if line[p] == "<":
        q = line.find(">", p + 1, end)
        if q != -1:
            return line[p + 1:q], p + 1, q
    q = p
    while q < end and line[q] not in " \t":
        q += 1
    rest = line[q:end]
    if rest.strip() and not _rest_is_title(rest):
        # 未用 <...> 包裹且残留不是 title：整段按含空格 target 处理
        r = end
        while r > p and line[r - 1] in " \t":
            r -= 1
        return line[p:r], p, r
    return line[p:q], p, q


def parse_def_target(line, start):
    """解析引用式定义冒号后的 target。"""
    p = start
    n = len(line)
    while p < n and line[p] in " \t":
        p += 1
    if p >= n:
        return None, p, p
    if line[p] == "<":
        q = line.find(">", p + 1)
        if q != -1:
            return line[p + 1:q], p + 1, q
    q = p
    while q < n and line[q] not in " \t":
        q += 1
    rest = line[q:]
    if rest.strip() and not _rest_is_title(rest):
        r = n
        while r > p and line[r - 1] in " \t":
            r -= 1
        return line[p:r], p, r
    return line[p:q], p, q


def parse_document(text):
    contents = split_lines(text)
    flags = fence_flags(contents)
    slugger = Slugger()
    slugs = set()
    defs = []
    constructs = []

    for idx, content in enumerate(contents):
        lineno = idx + 1
        if flags[idx]:
            continue
        mh = _HEADING_RE.match(content)
        if mh:
            title = mh.group(2).strip()
            title = re.sub(r"\s+#+\s*$", "", title).strip()
            clean = clean_heading_text(title)
            if clean:
                slugs.add(slugger.slug(clean))

        masked = mask_inline_code(content)
        md = _REF_DEF_RE.match(masked)
        if md:
            target, ts, te = parse_def_target(content, md.start(2))
            if target:
                raw_id = content[md.start(1):md.end(1)]
                defs.append({
                    "line": lineno,
                    "id": norm_ref_id(raw_id),
                    "raw_id": raw_id.strip(),
                    "target": target,
                    "start": ts,
                    "end": te,
                })
            continue

        constructs.extend(scan_inline_constructs(content, masked, lineno))

    return {
        "lines": contents,
        "slugs": slugs,
        "defs": defs,
        "constructs": constructs,
    }


def scan_inline_constructs(content, masked, lineno):
    out = []
    n = len(masked)
    i = 0
    while i < n:
        if masked[i] != "[" or is_escaped(masked, i):
            i += 1
            continue
        is_image = (i > 0 and masked[i - 1] == "!"
                    and not is_escaped(masked, i - 1))
        j = find_matching_bracket(masked, i + 1)
        if j is None:
            i += 1
            continue
        nxt = j + 1
        if nxt < n and masked[nxt] == "(":
            endp = find_matching_paren(masked, nxt)
            if endp is not None:
                target, ts, te = parse_inline_target(content, nxt + 1, endp)
                if target:
                    out.append({
                        "type": "inline",
                        "kind": "image" if is_image else "link",
                        "line": lineno,
                        "target": target,
                        "start": ts,
                        "end": te,
                    })
                i = endp + 1
                continue
        elif nxt < n and masked[nxt] == "[":
            j2 = masked.find("]", nxt + 1)
            if j2 != -1:
                id_text = content[nxt + 1:j2]
                if not id_text.strip():
                    id_text = content[i + 1:j]
                out.append({
                    "type": "ref",
                    "kind": "image" if is_image else "reference",
                    "line": lineno,
                    "id": norm_ref_id(id_text),
                    "raw_id": id_text.strip(),
                })
                i = j2 + 1
                continue
        i += 1
    return out


# ---------------------------------------------------------------- 路径与 URL 分类

def split_target(target):
    """拆出路径部分与 ?query#fragment 后缀。"""
    hash_idx = target.find("#")
    before_frag = target if hash_idx == -1 else target[:hash_idx]
    frag = "" if hash_idx == -1 else target[hash_idx + 1:]
    q_idx = before_frag.find("?")
    path_part = before_frag if q_idx == -1 else before_frag[:q_idx]
    query = "" if q_idx == -1 else before_frag[q_idx:]
    suffix = query + (("#" + frag) if hash_idx != -1 else "")
    return path_part, suffix, frag, hash_idx != -1


def classify_target(target):
    low = target.lower()
    if low.startswith("http://") or low.startswith("https://"):
        return "http"
    if low.startswith("http:") or low.startswith("https:") or _ABS_SCHEME_RE.match(low):
        return "http"
    if low.startswith("file:"):
        return "file"
    if "://" in target:
        scheme = target.split("://", 1)[0].lower()
        if scheme in _SKIP_SCHEMES:
            return "skip"
        return "bad_scheme"
    m = _SCHEME_RE.match(target)
    if m:
        scheme = m.group(1).lower()
        if len(scheme) == 1:
            return "local"
        if scheme in _SKIP_SCHEMES:
            return "skip"
        return "skip"
    return "local"


def validate_http_url(target):
    if re.search(r"\s", target):
        return "URL 含空白字符"
    low = target.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        return "协议拼写错误或缺少 //"
    try:
        parts = urlsplit(target)
    except ValueError as exc:
        return "URL 无法解析：%s" % exc
    if not parts.netloc or not parts.hostname:
        return "缺少主机名"
    try:
        parts.port
    except ValueError:
        return "端口非法"
    return None


def is_absolute_like(path_part):
    return (path_part.startswith("/") or path_part.startswith("\\")
            or bool(_DRIVE_RE.match(path_part)))


def ci_lookup(base_dir, rel_posix):
    """在 base_dir 下按大小写不敏感方式查找相对路径，返回 (绝对路径, 真实相对路径)。"""
    norm = posixpath.normpath(rel_posix) if rel_posix else "."
    if norm == ".":
        return base_dir, "."
    if norm == ".." or norm.startswith("../"):
        full = os.path.normpath(os.path.join(base_dir, *norm.split("/")))
        if os.path.exists(full):
            return full, norm
        return None, norm
    cur = base_dir
    actual_parts = []
    for part in norm.split("/"):
        if part in ("", "."):
            continue
        try:
            entries = os.listdir(cur)
        except OSError:
            return None, norm
        if part in entries:
            actual = part
        else:
            matches = sorted(e for e in entries if e.lower() == part.lower())
            if not matches:
                return None, norm
            actual = matches[0]
        actual_parts.append(actual)
        cur = os.path.join(cur, actual)
    if not os.path.exists(cur):
        return None, norm
    return cur, "/".join(actual_parts)


def path_escapes_root(base_dir, root_abs, rel_posix):
    full = os.path.normpath(os.path.join(base_dir, *rel_posix.split("/")))
    root = os.path.abspath(root_abs)
    full = os.path.abspath(full)
    try:
        if os.path.commonpath([root, full]) != root:
            return True
    except ValueError:
        return True
    return False


def is_markdown_path(path):
    return os.path.splitext(path)[1].lower() in _MARKDOWN_EXTS


# ---------------------------------------------------------------- 审计

class Auditor:
    def __init__(self, root_abs, skip_external=False):
        self.root_abs = os.path.abspath(root_abs)
        self.skip_external = skip_external
        self.slug_cache = {}

    def slugs_for(self, path):
        abs_p = os.path.abspath(path)
        if abs_p not in self.slug_cache:
            try:
                raw = Path(abs_p).read_bytes()
                if raw.startswith(codecs.BOM_UTF8):
                    raw = raw[3:]
                text = raw.decode("utf-8", errors="replace")
                self.slug_cache[abs_p] = parse_document(text)["slugs"]
            except OSError:
                self.slug_cache[abs_p] = set()
        return self.slug_cache[abs_p]

    def audit_file(self, file_path):
        raw = Path(file_path).read_bytes()
        if raw.startswith(codecs.BOM_UTF8):
            raw = raw[3:]
        text = raw.decode("utf-8", errors="replace")
        doc = parse_document(text)
        base_dir = os.path.dirname(os.path.abspath(file_path))
        own_slugs = doc["slugs"]
        findings = []
        fixes = []

        def add(code, kind, target, message, lineno):
            findings.append({
                "file": file_path,
                "line": lineno,
                "kind": kind,
                "target": target,
                "code": code,
                "message": message,
            })

        defs_by_id = {}
        for d in doc["defs"]:
            defs_by_id.setdefault(d["id"], d)

        for d in doc["defs"]:
            self.check_target(
                d["target"], d["line"], "reference", file_path, base_dir,
                own_slugs, (d["start"], d["end"]), add, fixes)

        for c in doc["constructs"]:
            if c["type"] == "inline":
                self.check_target(
                    c["target"], c["line"], c["kind"], file_path, base_dir,
                    own_slugs, (c["start"], c["end"]), add, fixes)
            else:
                rid = c["id"]
                if rid not in defs_by_id:
                    add("undefined_ref", c["kind"], c["raw_id"] or rid,
                        "引用式链接 id 未定义：%s" % (c["raw_id"] or rid), c["line"])

        return findings, fixes

    def check_target(self, target, lineno, kind, file_path, base_dir,
                     own_slugs, span, add, fixes):
        if not target:
            return
        state = classify_target(target)
        if state == "http":
            if self.skip_external:
                return
            err = validate_http_url(target)
            if err:
                add("bad_url", kind, target, err, lineno)
            return
        if state == "bad_scheme":
            if self.skip_external:
                return
            scheme = target.split("://", 1)[0]
            add("bad_url", kind, target, "协议拼写错误或未知协议：%s://" % scheme, lineno)
            return
        if state == "skip":
            return
        if state == "file":
            add("unsafe_path", kind, target, "file:// 路径不安全，应改为相对路径", lineno)
            return

        path_part, suffix, frag, has_frag = split_target(target)
        if path_part == "":
            if has_frag and frag.strip():
                self.check_anchor(frag, own_slugs, target, kind, lineno, add)
            return

        if is_absolute_like(path_part):
            add("unsafe_path", kind, target, "绝对路径不安全，应改为相对路径", lineno)
            return

        p_bs = path_part.replace("\\", "/")
        p_dec = unquote(p_bs).replace("\\", "/")

        unsafe = "\\" in path_part
        if path_escapes_root(base_dir, self.root_abs, p_bs):
            unsafe = True
        if p_dec != p_bs and path_escapes_root(base_dir, self.root_abs, p_dec):
            unsafe = True
        if unsafe:
            add("unsafe_path", kind, target,
                "路径含反斜杠或 .. 越界，应使用规范相对路径", lineno)

        found_full, found_rel = ci_lookup(base_dir, p_bs)
        used_dec = False
        if found_full is None and p_dec != p_bs:
            found_full, found_rel = ci_lookup(base_dir, p_dec)
            used_dec = found_full is not None

        if found_full is None:
            add("broken_file", kind, target, "本地目标文件不存在：%s" % path_part, lineno)
            return

        new_path = found_rel
        case_mismatch = (new_path != p_bs and new_path.lower() == p_bs.lower())
        if used_dec:
            add("broken_file", kind, target,
                "路径含百分号编码，字面路径不存在；解码后为：%s" % new_path, lineno)
        if case_mismatch:
            add("broken_file", kind, target,
                "大小写与磁盘不一致，磁盘上的文件名为：%s" % new_path, lineno)

        new_target = new_path + suffix
        if new_target != target:
            if "\\" in path_part:
                reason = "反斜杠归一为 /"
            elif used_dec:
                reason = "百分号编码解码"
            else:
                reason = "按磁盘真实文件名修正大小写"
            fixes.append({
                "file": file_path,
                "line": lineno,
                "start": span[0],
                "end": span[1],
                "old": target,
                "new": new_target,
                "reason": reason,
            })

        if has_frag and frag.strip():
            if is_markdown_path(found_full) and os.path.isfile(found_full):
                if os.path.abspath(found_full) == os.path.abspath(file_path):
                    slugs = own_slugs
                else:
                    slugs = self.slugs_for(found_full)
                self.check_anchor(frag, slugs, target, kind, lineno, add)

    def check_anchor(self, frag, slugs, target, kind, lineno, add):
        anchor = unquote(frag)
        if anchor in slugs or anchor.lower() in slugs:
            return
        add("broken_anchor", kind, target,
            "锚点不存在：%s" % anchor, lineno)


# ---------------------------------------------------------------- 文件收集与忽略

def matches_ignore(rel_path, patterns):
    rel = rel_path.replace("\\", "/")
    parts = rel.split("/")
    candidates = [rel, parts[-1]]
    for i in range(1, len(parts)):
        candidates.append("/".join(parts[:i]))
        candidates.append(parts[i - 1])
    for pat in patterns:
        p = pat.replace("\\", "/")
        if not p:
            continue
        for cand in candidates:
            if fnmatch.fnmatchcase(cand, p) or fnmatch.fnmatchcase(cand.lower(), p.lower()):
                return True
    return False


def _is_md_file(name):
    return os.path.splitext(name)[1].lower() in _MARKDOWN_EXTS


def collect_files(target, recursive, ignores):
    p = Path(target)
    if p.is_file():
        rel = p.name
        if matches_ignore(rel, ignores):
            return [], p.parent
        return [str(p)], p.parent
    root = p
    found = []
    if recursive:
        for dirpath, dirnames, filenames in os.walk(p):
            dirnames[:] = sorted(d for d in dirnames
                                 if d != ".git" and not d.startswith("_"))
            for name in filenames:
                if not _is_md_file(name):
                    continue
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, p)
                if matches_ignore(rel, ignores):
                    continue
                found.append(full)
    else:
        try:
            names = sorted(os.listdir(p))
        except OSError:
            names = []
        for name in names:
            full = os.path.join(str(p), name)
            if not os.path.isfile(full):
                continue
            if not _is_md_file(name):
                continue
            if matches_ignore(name, ignores):
                continue
            found.append(full)
    found.sort()
    return found, root


# ---------------------------------------------------------------- 修复

def apply_fixes(file_path, fix_items, stream):
    raw = Path(file_path).read_bytes()
    has_bom = raw.startswith(codecs.BOM_UTF8)
    body = raw[3:] if has_bom else raw
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return 0
    lines = text.splitlines(keepends=True)
    applied = 0
    seen = set()
    ordered = sorted(fix_items, key=lambda x: (x["line"], -x["start"]))
    for item in ordered:
        key = (item["line"], item["start"], item["end"], item["new"])
        if key in seen:
            continue
        seen.add(key)
        idx = item["line"] - 1
        if idx < 0 or idx >= len(lines):
            continue
        line = lines[idx]
        if line[item["start"]:item["end"]] != item["old"]:
            continue
        stream.write("[fix] %s:%d: %s -> %s (%s)\n" % (
            file_path, item["line"], item["old"], item["new"], item["reason"]))
        lines[idx] = line[:item["start"]] + item["new"] + line[item["end"]:]
        applied += 1
    if applied == 0:
        return 0
    new_text = "".join(lines)
    out = (codecs.BOM_UTF8 if has_bom else b"") + new_text.encode("utf-8")
    backup = Path(str(file_path) + ".bak")
    if not backup.exists():
        backup.write_bytes(raw)
    Path(file_path).write_bytes(out)
    return applied


# ---------------------------------------------------------------- 输出与入口

def split_levels(findings):
    errors = [f for f in findings if f["code"] in ERROR_CODES]
    warnings = [f for f in findings if f["code"] in WARNING_CODES]
    return errors, warnings


def print_human(findings, scanned, stream):
    ordered = sorted(findings, key=lambda f: (f["file"], f["line"], f["code"]))
    for f in ordered:
        level = "warning" if f["code"] in WARNING_CODES else "error"
        stream.write("[%s] %s  %s:%d  (%s)  %s  %s\n" % (
            level, f["code"], f["file"], f["line"], f["kind"],
            f["target"], f["message"]))
    errors, warnings = split_levels(findings)
    stream.write("汇总：error %d / warning %d（扫描 %d 个文件）\n" % (
        len(errors), len(warnings), scanned))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Markdown 链接与资源完整性检查及安全修复（纯标准库，不联网）")
    ap.add_argument("path", help="单个 .md 文件或目录")
    ap.add_argument("--recursive", action="store_true", help="目录模式递归子目录（默认非递归）")
    ap.add_argument("--fix", action="store_true", help="安全修复可确定的机械问题")
    ap.add_argument("--check", action="store_true", help="存在 error 时退出码 1")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                    help="用 glob 排除路径（可重复，如 _build/*）")
    ap.add_argument("--skip-external", action="store_true", help="跳过外部链接语法检查")
    args = ap.parse_args(argv)

    p = Path(args.path)
    if not p.exists():
        sys.stderr.write("[错误] 路径不存在：%s\n" % args.path)
        return 1
    if p.is_file() and not _is_md_file(p.name):
        sys.stderr.write("[错误] 不是 Markdown 文件（.md）：%s\n" % args.path)
        return 1
    if not p.is_file() and not p.is_dir():
        sys.stderr.write("[错误] 不支持的路径类型：%s\n" % args.path)
        return 1

    files, root = collect_files(args.path, args.recursive, args.ignore)
    root_abs = os.path.abspath(str(root))

    auditor = Auditor(root_abs, skip_external=args.skip_external)
    findings = []
    fixes = []
    for f in files:
        fs, fx = auditor.audit_file(f)
        findings.extend(fs)
        fixes.extend(fx)

    if args.fix and fixes:
        fix_stream = sys.stderr if args.json else sys.stdout
        by_file = {}
        for item in fixes:
            by_file.setdefault(item["file"], []).append(item)
        for f in files:
            if f in by_file:
                apply_fixes(f, by_file[f], fix_stream)
        auditor = Auditor(root_abs, skip_external=args.skip_external)
        findings = []
        for f in files:
            fs, _ = auditor.audit_file(f)
            findings.extend(fs)

    errors, warnings = split_levels(findings)
    if args.json:
        out = {
            "scanned": len(files),
            "errors": errors,
            "warnings": warnings,
            "summary": {"error": len(errors), "warning": len(warnings)},
        }
        sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    else:
        print_human(findings, len(files), sys.stdout)

    if args.check and errors:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
