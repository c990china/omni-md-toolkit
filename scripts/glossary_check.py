# -*- coding: utf-8 -*-
"""术语表一致性检查与安全自动替换（glossary_check）。

输入术语表（JSON / CSV / TSV）与单篇或目录 Markdown，检出非规范术语写法
（variants）并报告不一致；加 ``--apply`` 才写回修正（默认干跑）。
默认跳过围栏代码块、行内代码与文档开头的 YAML frontmatter，避免误改代码。

用法：
    python scripts/glossary_check.py terms.json "a.md"
    python scripts/glossary_check.py terms.csv "docs" --recursive --json
    python scripts/glossary_check.py terms.json "docs" -r --apply
    python scripts/glossary_check.py terms.json "docs" -r --check

退出码：0 正常（含干跑与 --apply 成功）；1 路径/术语表/编码/写盘错误；
2 --check 检出不一致（CI 门禁；--apply --check 应用后无剩余不一致则 0）。
"""
import argparse
import csv
import datetime
import fnmatch
import json
import os
import shutil
import re
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


class GlossaryError(Exception):
    """可预期的输入/术语表/编码/写盘错误（干净中文提示，退出码 1）。"""


# ---------------------------------------------------------------- 术语表解析

_ASCII_ALNUM = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")


def _is_ascii_alnum(ch):
    return ch in _ASCII_ALNUM


def _read_text_file(path, what):
    try:
        raw = Path(path).read_bytes()
    except OSError as exc:
        raise GlossaryError(f"{what}读取失败：{path}（{exc}）")
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise GlossaryError(f"{what}不是有效的 UTF-8：{path}")


def _add_term(terms, seen, canonical, variants):
    if not isinstance(canonical, str) or not canonical.strip():
        raise GlossaryError("术语表错误：canonical 不可为空")
    canonical = canonical.strip()
    if not isinstance(variants, list):
        raise GlossaryError(f"术语表错误：{canonical} 的 variants 必须是列表")
    clean_variants = []
    for item in variants:
        if not isinstance(item, str):
            raise GlossaryError(f"术语表错误：{canonical} 的 variants 只能包含字符串")
        item = item.strip()
        if not item:
            raise GlossaryError(f"术语表错误：{canonical} 的 variant 不可为空")
        if item == canonical:
            raise GlossaryError(f"术语表错误：variant 与 canonical 相同（{canonical}）")
        prev = seen.get(item)
        if prev is not None and prev != canonical:
            raise GlossaryError(
                f"术语表冲突：variant “{item}” 同时映射到 “{prev}” 与 “{canonical}”")
        seen[item] = canonical
        if item not in clean_variants:
            clean_variants.append(item)
    terms.append({
        "canonical": canonical,
        "variants": clean_variants,
        "aliases": [],
    })


def _parse_json_glossary(text, path):
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise GlossaryError(f"术语表 JSON 非法：{path}（{exc}）")
    if not isinstance(data, dict):
        raise GlossaryError(f"术语表 JSON 顶层必须是对象：{path}")

    terms = []
    seen = {}
    if "terms" in data and isinstance(data["terms"], list) and all(
            isinstance(x, dict) for x in data["terms"]):
        entries = data["terms"]
        for entry in entries:
            if "canonical" not in entry:
                raise GlossaryError("术语表错误：terms 条目缺少 canonical")
            canonical = entry.get("canonical")
            variants = entry.get("variants", [])
            if variants is None:
                variants = []
            if not isinstance(variants, list):
                raise GlossaryError(f"术语表错误：{canonical} 的 variants 必须是列表")
            aliases = entry.get("aliases", [])
            if aliases is None:
                aliases = []
            if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
                raise GlossaryError(f"术语表错误：{canonical} 的 aliases 只能包含字符串")
            _add_term(terms, seen, canonical, variants)
            terms[-1]["aliases"] = [a.strip() for a in aliases if a.strip()]
    else:
        for canonical, variants in data.items():
            if not isinstance(variants, list):
                raise GlossaryError(
                    f"术语表错误：{canonical} 对应的 variants 必须是列表")
            _add_term(terms, seen, canonical, variants)

    if not terms:
        raise GlossaryError("术语表为空：至少需要 1 条术语")
    return terms


def _parse_csv_glossary(text, path, delimiter):
    rows = list(csv.reader(text.splitlines(), delimiter=delimiter))
    terms = []
    seen = {}
    header_checked = False
    for row in rows:
        if not row or all(not cell.strip() for cell in row):
            continue
        if not header_checked:
            header_checked = True
            if row[0].strip().lower().startswith("canonical"):
                continue
        if len(row) < 2:
            raise GlossaryError(f"术语表列数不足（至少需要 canonical 与 variant 两列）：{path}")
        canonical = row[0].strip()
        if not canonical:
            raise GlossaryError("术语表错误：canonical 不可为空")
        _add_term(terms, seen, canonical, row[1:])
    if not terms:
        raise GlossaryError("术语表为空：至少需要 1 条术语")
    return terms


def load_glossary(path):
    p = Path(path)
    if not p.exists():
        raise GlossaryError(f"术语表不存在：{path}")
    if not p.is_file():
        raise GlossaryError(f"术语表不是文件：{path}")
    text = _read_text_file(p, "术语表")
    suffix = p.suffix.lower()
    if suffix in (".csv", ".tsv"):
        return _parse_csv_glossary(text, path, "\t" if suffix == ".tsv" else ",")
    if suffix == ".json":
        return _parse_json_glossary(text, path)
    raise GlossaryError(f"不支持的术语表格式（需 .json / .csv / .tsv）：{path}")


# ---------------------------------------------------------------- 匹配器

def _variant_pattern(variant, ignore_case):
    pat = re.escape(variant)
    if _is_ascii_alnum(variant[0]):
        pat = r"(?<![A-Za-z0-9_-])" + pat
    if _is_ascii_alnum(variant[-1]):
        pat = pat + r"(?![A-Za-z0-9_-])"
    if ignore_case and variant.isascii():
        pat = "(?i:" + pat + ")"
    return pat


class Matcher:
    def __init__(self, terms, ignore_case=False):
        entries = []
        order = 0
        for term in terms:
            for variant in term["variants"]:
                entries.append((variant, term["canonical"], order))
                order += 1
        entries.sort(key=lambda e: (-len(e[0]), e[2]))
        self.entries = entries
        if entries:
            parts = []
            for idx, (variant, _canonical, _order) in enumerate(entries):
                parts.append("(?P<v%d>%s)" % (idx, _variant_pattern(variant, ignore_case)))
            self.pattern = re.compile("|".join(parts))
        else:
            self.pattern = None

    def canonical_for_match(self, match):
        return self.entries[int(match.lastgroup[1:])][1]


# ---------------------------------------------------------------- 代码保护

_FENCE_OPEN_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})(.*)$")


def _fence_close(line, ch, length):
    m = re.match(r"^[ \t]{0,3}([`~]+)[ \t]*$", line)
    if not m:
        return False
    run = m.group(1)
    return set(run) == {ch} and len(run) >= length


def _detect_frontmatter(lines):
    if not lines or lines[0].strip() != "---":
        return 0
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            return i + 1
    return 0


def build_allowed_mask(lines, include_code, include_frontmatter):
    allowed = [True] * len(lines)
    fm_end = 0 if include_frontmatter else _detect_frontmatter(lines)
    for i in range(fm_end):
        allowed[i] = False
    if include_code:
        return allowed
    in_fence = False
    fence_char = ""
    fence_len = 0
    for i in range(fm_end, len(lines)):
        line = lines[i]
        if in_fence:
            allowed[i] = False
            if _fence_close(line, fence_char, fence_len):
                in_fence = False
        else:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                allowed[i] = False
                in_fence = True
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
    return allowed


def split_inline_code(line):
    """把一行拆成 (text, start_col_index, is_code) 片段；未闭合反引号不算代码。"""
    segments = []
    n = len(line)
    i = 0
    buf_start = 0
    while i < n:
        if line[i] == "`":
            j = i
            while j < n and line[j] == "`":
                j += 1
            run = j - i
            k = j
            found = -1
            while k < n:
                if line[k] == "`":
                    m = k
                    while m < n and line[m] == "`":
                        m += 1
                    if m - k == run:
                        found = m
                        break
                    k = m
                else:
                    k += 1
            if found != -1:
                if i > buf_start:
                    segments.append((line[buf_start:i], buf_start, False))
                segments.append((line[i:found], i, True))
                i = found
                buf_start = found
            else:
                i = j
        else:
            i += 1
    if buf_start < n:
        segments.append((line[buf_start:], buf_start, False))
    if not segments:
        segments.append(("", 0, False))
    return segments


# ---------------------------------------------------------------- 单行/文件扫描

def _context_for(line, start, end):
    left = max(0, start - 20)
    right = min(len(line), end + 20)
    return line[left:right].strip()


def scan_line(line, line_no, matcher, include_code):
    """返回 (new_line, occurrences)。单轮替换：不回头扫描替换产生的文本。"""
    if matcher.pattern is None:
        return line, []
    segments = [(line, 0, False)] if include_code else split_inline_code(line)
    occurrences = []
    new_parts = []
    for text, base, is_code in segments:
        if is_code:
            new_parts.append(text)
            continue
        last = 0
        for m in matcher.pattern.finditer(text):
            start = base + m.start()
            end = base + m.end()
            canonical = matcher.canonical_for_match(m)
            variant = matcher.entries[int(m.lastgroup[1:])][0]
            if m.group(0) == canonical:
                continue
            occurrences.append({
                "line": line_no,
                "column": start + 1,
                "variant": variant,
                "canonical": canonical,
                "term": canonical,
                "context": _context_for(line, start, end),
            })
            new_parts.append(text[last:m.start()])
            new_parts.append(canonical)
            last = m.end()
        new_parts.append(text[last:])
    return "".join(new_parts), occurrences


def scan_text(text, matcher, include_code=False, include_frontmatter=False):
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    allowed = build_allowed_mask(lines, include_code, include_frontmatter)
    new_lines = []
    occurrences = []
    for idx, line in enumerate(lines):
        if not allowed[idx]:
            new_lines.append(line)
            continue
        new_line, occs = scan_line(line, idx + 1, matcher, include_code)
        new_lines.append(new_line)
        occurrences.extend(occs)
    return new_lines, occurrences


def detect_newline(text):
    crlf = text.count("\r\n")
    lf_total = text.count("\n")
    lf = lf_total - crlf
    return "\r\n" if crlf > lf else "\n"


# ---------------------------------------------------------------- 文件收集

def _normalize_exts(raw):
    exts = []
    for part in raw.split(","):
        part = part.strip().lower()
        if not part:
            continue
        if not part.startswith("."):
            part = "." + part
        if part not in exts:
            exts.append(part)
    if not exts:
        raise GlossaryError("--ext 至少需要一个扩展名，例如 .md,.markdown")
    return exts


def _ignored(rel_posix, patterns):
    return any(fnmatch.fnmatchcase(rel_posix, pat) for pat in patterns)


def _excluded_dir(name):
    return name == ".git" or name.startswith("_") or name == "_glossary_check_backup"


def collect_files(root, recursive, exts, ignore_patterns):
    files = []
    skipped = []

    def rel_posix(p):
        return p.relative_to(root).as_posix()

    if recursive:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            filenames.sort()
            base = Path(dirpath)
            kept = []
            for d in dirnames:
                rel = rel_posix(base / d)
                if _excluded_dir(d) or _ignored(rel, ignore_patterns):
                    skipped.append(rel)
                else:
                    kept.append(d)
            dirnames[:] = kept
            for fn in filenames:
                rel = rel_posix(base / fn)
                if _ignored(rel, ignore_patterns):
                    skipped.append(rel)
                    continue
                if Path(fn).suffix.lower() in exts:
                    files.append((base / fn, rel))
    else:
        try:
            entries = sorted(os.scandir(root), key=lambda e: e.name)
        except OSError as exc:
            raise GlossaryError(f"目录读取失败：{root}（{exc}）")
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                if _excluded_dir(entry.name) or _ignored(entry.name, ignore_patterns):
                    skipped.append(entry.name)
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            rel = entry.name
            if _ignored(rel, ignore_patterns):
                skipped.append(rel)
                continue
            if Path(rel).suffix.lower() in exts:
                files.append((Path(entry.path), rel))
    files.sort(key=lambda item: item[1])
    return files, skipped


# ---------------------------------------------------------------- 写盘 / 备份

def _atomic_write_all(changed_items, backup_dir, backup_enabled):
    staged = []
    created_backup = False
    try:
        for item in changed_items:
            parent = item["abs"].parent
            fd, tmp_name = tempfile.mkstemp(prefix=".glossary_check_", suffix=".tmp",
                                            dir=str(parent))
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(item["new_bytes"])
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
            staged.append(tmp_name)

        if backup_enabled and backup_dir is not None:
            backup_dir.mkdir(parents=True, exist_ok=True)
            created_backup = True
            for item in changed_items:
                dest = backup_dir / item["rel"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(item["original_bytes"])
                try:
                    shutil.copymode(str(item["abs"]), str(dest))
                except OSError:
                    pass

        for item, tmp_name in zip(changed_items, staged):
            try:
                shutil.copymode(str(item["abs"]), tmp_name)
            except OSError:
                pass
            os.replace(tmp_name, str(item["abs"]))
        staged = []
    finally:
        for tmp_name in staged:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return created_backup


# ---------------------------------------------------------------- 主流程

def run(args):
    glossary_path = Path(args.glossary)
    terms = load_glossary(glossary_path)

    if args.max_files is not None and args.max_files <= 0:
        raise GlossaryError("--max-files 必须为正整数")
    max_files = args.max_files or 0

    exts = _normalize_exts(args.ext)

    input_path = Path(args.path)
    if not input_path.exists():
        raise GlossaryError(f"输入路径不存在：{args.path}")
    if input_path.is_file():
        if input_path.suffix.lower() not in exts:
            raise GlossaryError(f"输入路径不是 .md 文件或目录：{args.path}")
        scan_root = input_path.parent
        if _ignored(input_path.name, args.ignore):
            files, skipped = [], [input_path.name]
        else:
            files, skipped = [(input_path, input_path.name)], []
    elif input_path.is_dir():
        scan_root = input_path
        files, skipped = collect_files(scan_root, args.recursive, exts, args.ignore)
    else:
        raise GlossaryError(f"输入路径既不是文件也不是目录：{args.path}")

    if max_files and len(files) > max_files:
        raise GlossaryError(f"文件数超过 --max-files 上限：共 {len(files)} 个，上限 {max_files}")

    backup_arg = Path(args.backup) if args.backup else None
    if backup_arg is not None and backup_arg.exists() and not backup_arg.is_dir():
        raise GlossaryError(f"--backup 指向的是已有普通文件：{args.backup}")

    matcher = Matcher(terms, ignore_case=args.ignore_case)

    file_results = []
    changed_items = []
    total_occurrences = 0
    for abs_path, rel in files:
        try:
            raw = abs_path.read_bytes()
        except OSError as exc:
            raise GlossaryError(f"文件读取失败：{rel}（{exc}）")
        original_bytes = raw
        body = raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            raise GlossaryError(f"文件不是有效的 UTF-8：{rel}")
        newline = detect_newline(text)
        new_lines, occurrences = scan_text(
            text, matcher,
            include_code=args.include_code,
            include_frontmatter=args.include_frontmatter,
        )
        normalized_old = text.replace("\r\n", "\n").replace("\r", "\n")
        normalized_new = "\n".join(new_lines)
        if occurrences:
            file_results.append({"path": rel, "occurrences": occurrences})
            total_occurrences += len(occurrences)
        if occurrences and normalized_new != normalized_old:
            new_text = newline.join(new_lines)
            changed_items.append({
                "abs": abs_path,
                "rel": rel,
                "original_bytes": original_bytes,
                "new_bytes": new_text.encode("utf-8"),
            })

    backup_dir_str = None
    residual = 0
    if args.apply and changed_items:
        backup_enabled = not args.no_backup
        backup_root = None
        if backup_enabled:
            if backup_arg is not None:
                backup_root = backup_arg
            else:
                stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                backup_root = scan_root / "_glossary_check_backup" / stamp
            backup_dir_str = str(backup_root)
        try:
            _atomic_write_all(changed_items, backup_root, backup_enabled)
        except OSError as exc:
            raise GlossaryError(f"写盘失败：{exc}")

        if args.check:
            for item in changed_items:
                new_text = item["new_bytes"].decode("utf-8")
                _lines, residual_occs = scan_text(
                    new_text, matcher,
                    include_code=args.include_code,
                    include_frontmatter=args.include_frontmatter,
                )
                residual += len(residual_occs)

    result = {
        "glossary": str(glossary_path),
        "scanned": len(files),
        "inconsistent_files": len(file_results),
        "occurrences": total_occurrences,
        "applied": bool(args.apply),
        "backup": backup_dir_str,
        "files": file_results,
        "skipped": skipped,
    }

    json_text = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    if args.report:
        try:
            Path(args.report).write_text(json_text + "\n", encoding="utf-8")
        except OSError as exc:
            raise GlossaryError(f"报告写入失败：{args.report}（{exc}）")

    if args.json:
        print(json_text)
        summary = (f"扫描 {result['scanned']} 个文件，"
                   f"{result['inconsistent_files']} 个不一致，"
                   f"共 {result['occurrences']} 处")
        if args.apply:
            summary += "（已应用）"
        sys.stderr.write(summary + "\n")
    else:
        _print_human(result)

    if args.check:
        if args.apply:
            return 2 if residual > 0 else 0
        return 2 if total_occurrences > 0 else 0
    return 0


def _print_human(result):
    print(f"术语表：{result['glossary']}")
    print(f"扫描文件：{result['scanned']}，不一致文件：{result['inconsistent_files']}，"
          f"不一致处数：{result['occurrences']}")
    for file_entry in result["files"]:
        print(f"\n{file_entry['path']}")
        for occ in file_entry["occurrences"]:
            print(f"  {occ['line']}:{occ['column']}  {occ['variant']} -> {occ['canonical']}"
                  f"  | {occ['context']}")
    if result["applied"]:
        if result["backup"]:
            print(f"\n已写回修正；备份目录：{result['backup']}")
        else:
            print("\n已写回修正（无备份）。")
    if result["skipped"]:
        print(f"\n跳过：{', '.join(str(x) for x in result['skipped'])}")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="glossary_check.py",
        description="术语表一致性检查与安全自动替换（默认干跑，--apply 写回）。",
    )
    parser.add_argument("glossary", help="术语表文件（JSON / CSV / TSV）")
    parser.add_argument("path", help="单个 .md 文件或目录")
    parser.add_argument("--recursive", action="store_true", help="递归扫描目录")
    parser.add_argument("--ext", default=".md,.markdown",
                        help="扫描的扩展名，逗号分隔（默认 .md,.markdown）")
    parser.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                        help="按相对 POSIX 路径忽略文件/目录，可重复")
    parser.add_argument("--ignore-case", action="store_true",
                        help="ASCII variant 不区分大小写匹配")
    parser.add_argument("--include-code", action="store_true",
                        help="关闭围栏代码块与行内代码保护")
    parser.add_argument("--include-frontmatter", action="store_true",
                        help="frontmatter 也参与检查")
    parser.add_argument("--apply", action="store_true", help="写回修正（默认干跑）")
    parser.add_argument("--check", action="store_true",
                        help="检出不一致时退出码 2（CI 门禁）")
    parser.add_argument("--backup", metavar="DIR", help="覆盖备份目录")
    parser.add_argument("--no-backup", action="store_true", help="关闭备份")
    parser.add_argument("--max-files", type=int, default=None, metavar="N",
                        help="最多扫描 N 个文件（默认 0 不限）")
    parser.add_argument("--json", action="store_true", help="stdout 输出单行 JSON")
    parser.add_argument("--report", metavar="FILE", help="把 JSON 报告写到文件")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except GlossaryError as exc:
        sys.stderr.write(f"[错误] {exc}\n")
        return 1
    except OSError as exc:
        sys.stderr.write(f"[错误] 执行失败：{exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
