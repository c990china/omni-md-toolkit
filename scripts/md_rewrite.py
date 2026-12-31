# -*- coding: utf-8 -*-
"""Markdown 批量替换与重写：按有序的字面量 / 正则规则改写正文，默认只干跑预览。

默认干跑（dry-run）：绝不写盘，打印逐文件命中数与汇总；``--diff`` 输出统一差异，
``--json`` 输出一行机器可读 JSON（人类日志走 stderr）。只有显式 ``--apply`` 才写回，
写前把每个将变动文件的原始字节备份到 ``_md_rewrite_backup/<时间戳>/``（或 ``--backup DIR``），
写回走「同目录临时文件 + os.replace」原子替换，并保留 UTF-8 无 BOM 与原始行尾风格（CRLF / LF）。

默认保护围栏代码块（``` / ~~~ 起止行）与行内反引号代码片段；``--include-code`` 关闭保护。

用法：
    python scripts/md_rewrite.py docs --replace OLD=NEW --diff
    python scripts/md_rewrite.py docs --rules rules.json --apply
    python scripts/md_rewrite.py a.md --regex "(\\w+)=(\\d+)"="\\2=\\1" --json

退出码：0 正常；1 路径 / 规则 / 编码 / 写盘错误；2 argparse 参数错误或 --fail-on-change 命中。
"""
import argparse
import difflib
import fnmatch
import json
import os
import shutil
import re
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

DEFAULT_EXTS = (".md", ".markdown")
DEFAULT_MAX_CHARS = 5000000
BACKUP_DIR_NAME = "_md_rewrite_backup"

_INLINE_CODE_RE = re.compile(r"(`+)(.*?)\1")
_FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")


class RewriteError(Exception):
    """可预期的用户错误：中文报错、退出码 1。"""


# ---------------------------------------------------------------- 规则加载

class _CliRuleAction(argparse.Action):
    """按命令行出现顺序记录 --replace / --regex 规则（保留二者混用时的先后）。"""

    def __init__(self, option_strings, dest, rule_type="literal", **kwargs):
        self.rule_type = rule_type
        super().__init__(option_strings, dest, **kwargs)

    def __call__(self, parser, namespace, values, option_string=None):
        items = getattr(namespace, "cli_rules", None)
        if items is None:
            items = []
            setattr(namespace, "cli_rules", items)
        items.append((self.rule_type, values))


def _parse_kv(raw, flag):
    if "=" not in raw:
        raise RewriteError(f"{flag} 参数缺少 '='，应写成 OLD=NEW：{raw}")
    find, repl = raw.split("=", 1)
    if find == "":
        raise RewriteError(f"{flag} 的查找串不能为空：{raw}")
    return find, repl


def load_rules_file(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        raise RewriteError(f"规则文件不存在：{path}")
    except UnicodeDecodeError:
        raise RewriteError(f"规则文件不是合法的 UTF-8 文本：{path}")
    except json.JSONDecodeError as exc:
        raise RewriteError(f"规则文件 JSON 非法：{path}（{exc}）")
    except OSError as exc:
        raise RewriteError(f"无法读取规则文件 {path}：{exc}")

    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise RewriteError("规则文件格式错误：顶层应为包含 rules 数组的对象")

    rules = []
    for idx, item in enumerate(data["rules"], 1):
        if not isinstance(item, dict):
            raise RewriteError(f"第 {idx} 条规则格式错误：应为对象")
        kind = item.get("type", "literal")
        if kind not in ("literal", "regex"):
            raise RewriteError(f"第 {idx} 条规则类型未知：{kind!r}（仅支持 literal / regex）")
        find = item.get("find")
        if not isinstance(find, str) or find == "":
            raise RewriteError(f"第 {idx} 条规则的 find 不能为空")
        repl = item.get("replace", "")
        if not isinstance(repl, str):
            raise RewriteError(f"第 {idx} 条规则的 replace 必须是字符串")
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise RewriteError(f"第 {idx} 条规则的 enabled 必须是 true / false")
        if enabled:
            rules.append((kind, find, repl))
    return rules


def collect_rules(args):
    raw_rules = []
    if args.rules:
        raw_rules.extend(load_rules_file(args.rules))
    for kind, raw in getattr(args, "cli_rules", None) or []:
        flag = "--replace" if kind == "literal" else "--regex"
        find, repl = _parse_kv(raw, flag)
        raw_rules.append((kind, find, repl))

    if not raw_rules:
        raise RewriteError("至少需要一条规则：用 --rules 指定文件，或给出 --replace / --regex")
    return compile_rules(raw_rules)


def compile_rules(raw_rules):
    compiled = []
    for idx, (kind, find, repl) in enumerate(raw_rules, 1):
        if kind == "literal":
            compiled.append((kind, find, repl))
        else:
            try:
                pattern = re.compile(find)
            except re.error as exc:
                raise RewriteError(f"第 {idx} 条规则正则编译失败（{find}）：{exc}")
            compiled.append((kind, pattern, repl))
    return compiled


# ---------------------------------------------------------------- 替换内核

def apply_rules_text(text, rules):
    """对一段文本按规则顺序串行应用，每条规则至多一轮；返回（新文本, 替换计数）。"""
    total = 0
    for kind, pattern, repl in rules:
        if kind == "literal":
            count = text.count(pattern)
            if count:
                text = text.replace(pattern, repl)
                total += count
        else:
            try:
                text, count = pattern.subn(repl, text)
            except re.error as exc:
                raise RewriteError(f"正则替换失败（{pattern.pattern}）：{exc}")
            total += count
    return text, total


def rewrite_prose_line(line, rules):
    """只改写行内反引号之外的正文段，代码片段原样保留。"""
    total = 0
    parts = []
    pos = 0
    for match in _INLINE_CODE_RE.finditer(line):
        start, end = match.span()
        if start > pos:
            seg, count = apply_rules_text(line[pos:start], rules)
            parts.append(seg)
            total += count
        parts.append(line[start:end])
        pos = end
    if pos < len(line):
        seg, count = apply_rules_text(line[pos:], rules)
        parts.append(seg)
        total += count
    return "".join(parts), total


def _fence_open(line):
    match = _FENCE_RE.match(line)
    if not match:
        return None
    marker = match.group(1)
    return marker[0], len(marker)


def _fence_close(line, fence):
    match = _FENCE_RE.match(line)
    if not match:
        return False
    marker = match.group(1)
    if marker[0] != fence[0] or len(marker) < fence[1]:
        return False
    return line[match.end():].strip() == ""


def detect_eol(text):
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "\r\n" if crlf > lf else "\n"


def rewrite_text(text, rules, include_code=False):
    """逐行按规则改写文本，按原文多数行尾还原行尾风格；返回（新文本, 替换计数）。"""
    eol = detect_eol(text)
    lines = text.replace("\r\n", "\n").split("\n")
    out_lines = []
    total = 0
    fence = None
    for line in lines:
        if include_code:
            new_line, count = apply_rules_text(line, rules)
        elif fence is not None:
            if _fence_close(line, fence):
                fence = None
            new_line, count = line, 0
        else:
            opened = _fence_open(line)
            if opened is not None:
                fence = opened
                new_line, count = line, 0
            else:
                new_line, count = rewrite_prose_line(line, rules)
        out_lines.append(new_line)
        total += count
    return eol.join(out_lines), total


# ---------------------------------------------------------------- 扫描与过滤

def parse_exts(raw):
    exts = []
    for piece in str(raw).split(","):
        piece = piece.strip().lower()
        if not piece:
            continue
        if not piece.startswith("."):
            piece = "." + piece
        if piece not in exts:
            exts.append(piece)
    if not exts:
        raise RewriteError("--ext 至少需要一个扩展名，例如 .md,.markdown")
    return tuple(exts)


def _has_ext(name, exts):
    return name.lower().endswith(exts)


def _is_ignored(rel_path, ignores):
    for pattern in ignores or []:
        if fnmatch.fnmatchcase(rel_path, pattern):
            return True
    return False


def _inside(path, parent):
    try:
        return os.path.commonpath([os.path.abspath(path), os.path.abspath(parent)]) == os.path.abspath(parent)
    except ValueError:
        return False


def collect_files(path_arg, exts, recursive, ignores, backup_root_abs):
    """返回（根目录, [(绝对路径, 相对 POSIX 路径)...]），按相对路径字典序稳定排序。"""
    if not os.path.exists(path_arg):
        raise RewriteError(f"路径不存在：{path_arg}")
    if os.path.isfile(path_arg):
        abs_file = os.path.abspath(path_arg)
        if not _has_ext(abs_file, exts):
            raise RewriteError(
                f"不是 Markdown 文件（扩展名不在 {', '.join(exts)} 中）：{path_arg}")
        root = os.path.dirname(abs_file)
        return root, [(abs_file, os.path.basename(abs_file))]
    if not os.path.isdir(path_arg):
        raise RewriteError(f"路径既不是文件也不是目录：{path_arg}")

    root = os.path.abspath(path_arg)
    files = []
    if not recursive:
        for name in os.listdir(root):
            abs_p = os.path.join(root, name)
            if not os.path.isfile(abs_p) or not _has_ext(name, exts):
                continue
            rel = name
            if _is_ignored(rel, ignores):
                continue
            files.append((abs_p, rel))
    else:
        for dirpath, dirnames, filenames in os.walk(root):
            kept = []
            for d in dirnames:
                if d == ".git" or d.startswith("_"):
                    continue
                abs_d = os.path.join(dirpath, d)
                if backup_root_abs and _inside(abs_d, backup_root_abs):
                    continue
                kept.append(d)
            dirnames[:] = sorted(kept)
            for name in filenames:
                if not _has_ext(name, exts):
                    continue
                abs_p = os.path.join(dirpath, name)
                rel = os.path.relpath(abs_p, root).replace(os.sep, "/")
                if _is_ignored(rel, ignores):
                    continue
                files.append((abs_p, rel))

    files.sort(key=lambda item: item[1])
    return root, files


# ---------------------------------------------------------------- 备份与写盘

def _unique_dir(path):
    candidate = path
    idx = 1
    while os.path.exists(candidate):
        candidate = f"{path}-{idx}"
        idx += 1
    return candidate


def prepare_backup_root(args, root_dir):
    if args.backup:
        backup_root = os.path.abspath(args.backup)
        if os.path.exists(backup_root) and not os.path.isdir(backup_root):
            raise RewriteError(f"--backup 指向的是已有文件，不是目录：{args.backup}")
        try:
            os.makedirs(backup_root, exist_ok=True)
        except OSError as exc:
            raise RewriteError(f"无法创建备份目录 {args.backup}：{exc}")
        return backup_root
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(root_dir, BACKUP_DIR_NAME, stamp)
    backup_root = _unique_dir(base)
    try:
        os.makedirs(backup_root, exist_ok=True)
    except OSError as exc:
        raise RewriteError(f"无法创建备份目录 {backup_root}：{exc}")
    return backup_root


def write_backup(backup_root, rel_path, raw_bytes):
    dest = os.path.join(backup_root, *rel_path.split("/"))
    try:
        parent = os.path.dirname(dest)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(dest, "wb") as fh:
            fh.write(raw_bytes)
    except OSError as exc:
        raise RewriteError(f"无法写入备份文件 {dest}：{exc}")


def atomic_write_bytes(path, data):
    parent = os.path.dirname(os.path.abspath(path))
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=".md_rewrite_", suffix=".tmp", dir=parent)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            shutil.copymode(path, tmp_path)
        except OSError:
            pass
        os.replace(tmp_path, path)
        tmp_path = None
    except OSError as exc:
        raise RewriteError(f"无法写入目标文件 {path}：{exc}")
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


# ---------------------------------------------------------------- CLI

def build_parser():
    p = argparse.ArgumentParser(
        prog="md_rewrite",
        description="Markdown 批量替换与重写规则引擎（默认干跑预览，--apply 才写盘并自动备份）",
    )
    p.add_argument("path", help="单个 .md 文件或目录（目录默认非递归，--recursive 递归）")
    p.add_argument("--rules", default=None, metavar="FILE",
                   help="JSON 规则文件：{\"rules\": [{\"type\": \"literal|regex\", \"find\": \"...\", \"replace\": \"...\", \"enabled\": true}]}")
    p.add_argument("--replace", dest="cli_rules", action=_CliRuleAction, rule_type="literal",
                   metavar="OLD=NEW", help="字面量替换（可重复，按命令行顺序追加在文件规则之后）")
    p.add_argument("--regex", dest="cli_rules", action=_CliRuleAction, rule_type="regex",
                   metavar="PATTERN=REPL", help="正则替换，REPL 支持 \\1 / \\g<name>（可重复）")
    p.add_argument("--recursive", action="store_true", help="递归扫描子目录（默认仅当前目录）")
    p.add_argument("--ext", default=".md,.markdown", metavar=".md,.markdown",
                   help="扫描扩展名，逗号分隔，大小写不敏感（默认 .md,.markdown）")
    p.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                   help="按相对路径排除的 glob 模式（可重复）")
    p.add_argument("--include-code", action="store_true",
                   help="关闭代码保护：围栏代码块与行内代码也应用规则")
    p.add_argument("--backup", default=None, metavar="DIR",
                   help="备份根目录（默认 <目录>/_md_rewrite_backup/<YYYYMMDD-HHMMSS>/）")
    p.add_argument("--apply", action="store_true", help="写回变动文件（默认干跑不写盘）")
    p.add_argument("--diff", action="store_true", help="输出逐文件 unified diff")
    p.add_argument("--json", action="store_true",
                   help="stdout 只输出一行 JSON（人类日志走 stderr）")
    p.add_argument("--report", default=None, metavar="FILE",
                   help="把同一份 JSON 结果写入文件")
    p.add_argument("--max-files", type=int, default=0, metavar="N",
                   help="最多处理 N 个文件，0 不限；超限报错退出 1")
    p.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, metavar="N",
                   help=f"单文件字符数超过 N 跳过并计入 skipped（默认 {DEFAULT_MAX_CHARS}）")
    p.add_argument("--fail-on-change", action="store_true",
                   help="检测到待改写 / 已改写文件时退出码 2（CI 门禁）")
    return p


def _read_text_file(abs_path, rel_path):
    try:
        with open(abs_path, "rb") as fh:
            raw_bytes = fh.read()
    except OSError as exc:
        raise RewriteError(f"无法读取文件 {rel_path}：{exc}")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise RewriteError(f"文件不是合法的 UTF-8 文本：{rel_path}")
    has_bom = text.startswith("\ufeff")
    if has_bom:
        text = text[1:]
    return raw_bytes, text, has_bom


def _emit(stream, line=""):
    print(line, file=stream)


def main(argv=None):
    args = build_parser().parse_args(argv)

    log_stream = sys.stderr if args.json else sys.stdout

    try:
        if args.max_files < 0:
            raise RewriteError("--max-files 不能为负数")
        if args.max_chars <= 0:
            raise RewriteError("--max-chars 必须为正数")
        exts = parse_exts(args.ext)
        if args.backup and os.path.exists(args.backup) and not os.path.isdir(args.backup):
            raise RewriteError(f"--backup 指向的是已有文件，不是目录：{args.backup}")

        rules = collect_rules(args)

        backup_root_abs = os.path.abspath(args.backup) if args.backup else None
        root_dir, candidates = collect_files(
            args.path, exts, args.recursive, args.ignore, backup_root_abs)

        if args.max_files and len(candidates) > args.max_files:
            raise RewriteError(
                f"匹配到 {len(candidates)} 个文件，超过 --max-files 上限 {args.max_files}")

        records = []
        skipped = []
        for abs_path, rel_path in candidates:
            raw_bytes, text, has_bom = _read_text_file(abs_path, rel_path)
            if len(text) > args.max_chars:
                skipped.append(rel_path)
                continue
            after_text, count = rewrite_text(text, rules, include_code=args.include_code)
            changed = after_text != text
            records.append({
                "path": rel_path,
                "abs": abs_path,
                "raw": raw_bytes,
                "text": text,
                "after": after_text,
                "replacements": count,
                "changed": changed,
                "has_bom": has_bom,
            })

        changed_records = [r for r in records if r["changed"]]
        backup_created = None
        if args.apply and changed_records:
            backup_root = prepare_backup_root(args, root_dir)
            for rec in changed_records:
                write_backup(backup_root, rec["path"], rec["raw"])
            backup_created = backup_root
            for rec in changed_records:
                atomic_write_bytes(rec["abs"], rec["after"].encode("utf-8"))

        result = {
            "scanned": len(records) + len(skipped),
            "changed": len(changed_records),
            "replacements": sum(r["replacements"] for r in records),
            "applied": bool(args.apply),
            "backup": backup_created,
            "files": [
                {
                    "path": r["path"],
                    "replacements": r["replacements"],
                    "changed": r["changed"],
                }
                for r in records
            ],
            "skipped": skipped,
        }

        for rec in records:
            if rec["has_bom"]:
                _emit(log_stream, f"[提示] {rec['path']} 含 UTF-8 BOM，已剥离（写回按无 BOM 保存）")
            if rec["replacements"] or rec["changed"]:
                _emit(log_stream, f"{rec['path']}: {rec['replacements']} 处替换")
        for rel_path in skipped:
            _emit(log_stream, f"[跳过] {rel_path}: 超过 --max-chars {args.max_chars}")

        if args.diff:
            for rec in changed_records:
                before_lines = rec["text"].splitlines()
                after_lines = rec["after"].splitlines()
                diff_lines = list(difflib.unified_diff(
                    before_lines, after_lines,
                    fromfile=f"a/{rec['path']}", tofile=f"b/{rec['path']}", lineterm=""))
                for line in diff_lines:
                    _emit(log_stream, line)

        if args.apply and changed_records:
            _emit(log_stream, f"已写回 {len(changed_records)} 个文件；备份目录：{backup_created}")
        elif args.apply:
            _emit(log_stream, "没有文件需要改动（未创建备份目录）")
        else:
            _emit(log_stream, "（干跑模式，未写盘；加 --apply 写回文件）")
        _emit(log_stream, f"扫描 {result['scanned']} 个文件，{result['changed']} 个有变动，"
                          f"共 {result['replacements']} 处替换，跳过 {len(skipped)} 个")

        json_text = json.dumps(result, ensure_ascii=False)
        if args.json:
            print(json_text)
        if args.report:
            try:
                with open(args.report, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(json_text + "\n")
            except OSError as exc:
                raise RewriteError(f"无法写入报告文件 {args.report}：{exc}")

        if args.fail_on_change and changed_records:
            return 2
        return 0
    except RewriteError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
