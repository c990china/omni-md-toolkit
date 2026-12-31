# -*- coding: utf-8 -*-
"""文档契约合规检查：按声明式契约 JSON 校验 Markdown 的章节结构与元数据。

只做「用户自定义契约驱动」的章节、标题层级、frontmatter 与正文长度检查，
不做断链 / 表格 / 拼写检查（那是 md_lint 的职责）。纯标准库，只读输入，不修改任何 .md。

用法：
    python scripts/doc_contract.py contract.json docs/ --recursive --json
    omni-md-toolkit doc_contract contract.json a.md --strict --report report.json

退出码：0 正常输出报告；1 契约/路径/编码/写报告错误；2 --strict 存在 error，
或 --fail-on-warning 存在任意违规；argparse 参数错误为 2。
"""
import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


DEFAULT_EXTS = ".md,.markdown"
_CONTRACT_KEYS = {
    "name", "version", "h1", "sections", "require_order", "max_heading_jump",
    "max_heading_level", "forbid_empty_sections", "required_frontmatter", "min_body_chars",
}
_H1_KEYS = {"required", "single"}
_SECTION_KEYS = {"title", "level", "required", "pattern", "min_chars"}
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:\s+(.*))?$")
_FM_LINE_RE = re.compile(r"^([A-Za-z0-9_.\-]+)\s*:\s*(.*)$")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")


class UserError(Exception):
    """可直接展示给用户的中文错误（退出码 1，不直出 traceback）。"""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _unquote(raw):
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        inner = text[1:-1]
        if text[0] == '"':
            inner = re.sub(r'\\(["\\])', r"\1", inner)
        return inner
    return text


# ---------------------------------------------------------------- 契约加载与校验

def load_contract(path):
    p = Path(path)
    if not p.exists():
        raise UserError("契约文件不存在：%s" % path)
    if not p.is_file():
        raise UserError("契约路径不是文件：%s" % path)
    try:
        text = p.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UserError("契约文件不是合法的 UTF-8 编码：%s" % path) from exc
    except OSError as exc:
        raise UserError("读取契约文件失败：%s" % exc) from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise UserError("契约 JSON 非法：%s" % exc) from None
    return validate_contract(data)


def validate_contract(data):
    if not isinstance(data, dict):
        raise UserError("契约顶层必须是 JSON 对象")
    unknown = sorted(set(data) - _CONTRACT_KEYS)
    if unknown:
        raise UserError("契约包含未知字段：%s" % ", ".join(unknown))

    name = data.get("name", "doc-contract")
    if not isinstance(name, str) or not name.strip():
        raise UserError("契约字段 name 必须是非空字符串")
    version = data.get("version", 1)
    if not _is_int(version):
        raise UserError("契约字段 version 必须是整数")

    h1_raw = data.get("h1", {})
    if not isinstance(h1_raw, dict):
        raise UserError("契约字段 h1 必须是对象")
    unknown_h1 = sorted(set(h1_raw) - _H1_KEYS)
    if unknown_h1:
        raise UserError("契约字段 h1 包含未知字段：%s" % ", ".join(unknown_h1))
    h1 = {"required": False, "single": False}
    for key in ("required", "single"):
        if key in h1_raw:
            if not isinstance(h1_raw[key], bool):
                raise UserError("契约字段 h1.%s 必须是布尔值" % key)
            h1[key] = h1_raw[key]

    sections_raw = data.get("sections", [])
    if not isinstance(sections_raw, list):
        raise UserError("契约字段 sections 必须是数组")
    sections = []
    for idx, item in enumerate(sections_raw, 1):
        if not isinstance(item, dict):
            raise UserError("契约字段 sections 第 %d 项必须是对象" % idx)
        unknown_sec = sorted(set(item) - _SECTION_KEYS)
        if unknown_sec:
            raise UserError("契约字段 sections 第 %d 项包含未知字段：%s" % (idx, ", ".join(unknown_sec)))
        title = item.get("title")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            raise UserError("契约字段 sections 第 %d 项 title 必须是非空字符串" % idx)
        pattern_text = item.get("pattern")
        pattern = None
        if pattern_text is not None:
            if not isinstance(pattern_text, str) or not pattern_text:
                raise UserError("契约字段 sections 第 %d 项 pattern 必须是非空字符串" % idx)
            try:
                pattern = re.compile(pattern_text)
            except re.error as exc:
                raise UserError("契约字段 sections 第 %d 项 pattern 非法正则：%s" % (idx, exc)) from None
        if title is None and pattern is None:
            raise UserError("契约字段 sections 第 %d 项必须提供 title 或 pattern" % idx)
        level = item.get("level")
        if level is not None and (not _is_int(level) or not 1 <= level <= 6):
            raise UserError("契约字段 sections 第 %d 项 level 必须是 1–6 的整数" % idx)
        required = item.get("required", True)
        if not isinstance(required, bool):
            raise UserError("契约字段 sections 第 %d 项 required 必须是布尔值" % idx)
        min_chars = item.get("min_chars", 0)
        if not _is_int(min_chars) or min_chars < 0:
            raise UserError("契约字段 sections 第 %d 项 min_chars 必须是非负整数" % idx)
        sections.append({
            "title": title,
            "level": level,
            "required": required,
            "pattern": pattern,
            "pattern_text": pattern_text,
            "min_chars": min_chars,
            "index": idx - 1,
        })

    require_order = data.get("require_order", False)
    if not isinstance(require_order, bool):
        raise UserError("契约字段 require_order 必须是布尔值")
    max_heading_jump = data.get("max_heading_jump", 1)
    if not _is_int(max_heading_jump) or max_heading_jump <= 0:
        raise UserError("契约字段 max_heading_jump 必须是大于 0 的整数")
    max_heading_level = data.get("max_heading_level", 6)
    if not _is_int(max_heading_level) or not 1 <= max_heading_level <= 6:
        raise UserError("契约字段 max_heading_level 必须是 1–6 的整数")
    forbid_empty_sections = data.get("forbid_empty_sections", False)
    if not isinstance(forbid_empty_sections, bool):
        raise UserError("契约字段 forbid_empty_sections 必须是布尔值")
    required_frontmatter = data.get("required_frontmatter", [])
    if not isinstance(required_frontmatter, list):
        raise UserError("契约字段 required_frontmatter 必须是数组")
    for item in required_frontmatter:
        if not isinstance(item, str) or not item.strip():
            raise UserError("契约字段 required_frontmatter 的每一项必须是非空字符串")
    min_body_chars = data.get("min_body_chars", 0)
    if not _is_int(min_body_chars) or min_body_chars < 0:
        raise UserError("契约字段 min_body_chars 必须是非负整数")

    return {
        "name": name,
        "version": version,
        "h1": h1,
        "sections": sections,
        "require_order": require_order,
        "max_heading_jump": max_heading_jump,
        "max_heading_level": max_heading_level,
        "forbid_empty_sections": forbid_empty_sections,
        "required_frontmatter": required_frontmatter,
        "min_body_chars": min_body_chars,
    }


# ---------------------------------------------------------------- Markdown 解析

def parse_frontmatter(lines):
    """解析开头 --- 块里的简单 YAML 子集，返回 (dict, body_start_index)。"""
    if not lines or lines[0].strip() != "---":
        return {}, 0
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            end = i
            break
    if end is None:
        return {}, 0
    result = {}
    cur_key = None
    for raw in lines[1:end]:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- ") and cur_key is not None:
            if not isinstance(result.get(cur_key), list):
                result[cur_key] = []
            result[cur_key].append(_unquote(stripped[2:].strip()))
            continue
        match = _FM_LINE_RE.match(raw)
        if not match:
            cur_key = None
            continue
        key = match.group(1)
        value = match.group(2).strip()
        cur_key = key
        if value == "":
            result[key] = []
        elif value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            if not inner:
                result[key] = []
            else:
                result[key] = [_unquote(part) for part in inner.split(",") if part.strip()]
        else:
            result[key] = _unquote(value)
    return result, end + 1


def _strip_heading_inline(text):
    text = _LINK_RE.sub(r"\1", text)
    text = re.sub(r"`+", "", text)
    text = text.replace("**", "")
    return text.strip()


def parse_headings(lines, body_start):
    headings = []
    fence_char = None
    fence_len = 0
    for idx in range(body_start, len(lines)):
        line = lines[idx]
        fence = _FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            if fence_char is None:
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                fence_char = None
                fence_len = 0
            continue
        if fence_char is not None:
            continue
        match = _HEADING_RE.match(line)
        if not match:
            continue
        level = len(match.group(1))
        content = (match.group(2) or "").strip()
        content = re.sub(r"\s+#+\s*$", "", content)
        headings.append({
            "level": level,
            "text": _strip_heading_inline(content),
            "line": idx + 1,
            "index": idx,
        })
    return headings


def _section_body_chars(lines, headings, pos):
    heading = headings[pos]
    stop_index = len(lines)
    for nxt in headings[pos + 1:]:
        if nxt["level"] <= heading["level"]:
            stop_index = nxt["index"]
            break
    heading_indexes = {h["index"] for h in headings}
    chars = 0
    for idx in range(heading["index"] + 1, stop_index):
        if idx in heading_indexes:
            continue
        stripped = lines[idx].strip()
        if stripped:
            chars += len(stripped)
    return chars


def _doc_body_chars(lines, headings, body_start):
    heading_indexes = {h["index"] for h in headings}
    chars = 0
    for idx in range(body_start, len(lines)):
        if idx in heading_indexes:
            continue
        stripped = lines[idx].strip()
        if stripped:
            chars += len(stripped)
    return chars


# ---------------------------------------------------------------- 契约检查

def _section_matches(section, heading):
    if section["level"] is not None and heading["level"] != section["level"]:
        return False
    text = heading["text"]
    if section["title"] is not None and text != section["title"]:
        return False
    if section["pattern"] is not None and section["pattern"].search(text) is None:
        return False
    return True


def _section_label(section):
    if section["title"] is not None:
        return section["title"]
    return section["pattern_text"]


def _frontmatter_value_empty(value):
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list):
        return not any(isinstance(item, str) and item.strip() for item in value)
    return False


def check_document(text, rel_path, contract):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    frontmatter, body_start = parse_frontmatter(lines)
    headings = parse_headings(lines, body_start)
    violations = []

    def add(code, level, line, expected, actual, message):
        violations.append({
            "path": rel_path,
            "code": code,
            "line": line,
            "level": level,
            "expected": expected,
            "actual": actual,
            "message": message,
        })

    # H1 必需 / 唯一
    h1s = [h for h in headings if h["level"] == 1]
    if contract["h1"]["required"] and not h1s:
        add("missing_h1", "error", 0, "至少 1 个 H1", "0 个 H1", "缺少一级标题（H1）")
    if contract["h1"]["single"] and len(h1s) > 1:
        for extra in h1s[1:]:
            add("duplicate_h1", "error", extra["line"], "仅 1 个 H1",
                "第 %d 个 H1：%s" % (len(h1s), extra["text"]),
                "一级标题（H1）不唯一")

    # 标题层级越级 / 超限
    prev_level = 1
    for heading in headings:
        level = heading["level"]
        too_deep = level > contract["max_heading_level"]
        jumped = level - prev_level > contract["max_heading_jump"]
        if too_deep or jumped:
            details = []
            if jumped:
                details.append("层级增量 %d 超过上限 %d" % (level - prev_level, contract["max_heading_jump"]))
            if too_deep:
                details.append("层级 %d 超过上限 %d" % (level, contract["max_heading_level"]))
            add("heading_jump", "error", heading["line"],
                "相邻标题增量 <= %d 且层级 <= %d" % (contract["max_heading_jump"], contract["max_heading_level"]),
                "H%d（上一级 H%d）" % (level, prev_level),
                "标题层级越级：%s（%s）" % ("；".join(details), heading["text"] or "无标题"))
        prev_level = level

    # 必需章节 / 章节最小字数
    matched = []
    for section in contract["sections"]:
        first = None
        for heading in headings:
            if _section_matches(section, heading):
                first = heading
                break
        matched.append((section, first))
        label = _section_label(section)
        if section["required"] and first is None:
            add("missing_section", "error", 0, label, "未找到",
                "缺少必需章节：%s" % label)
        if first is not None and section["min_chars"] > 0:
            pos = headings.index(first)
            chars = _section_body_chars(lines, headings, pos)
            if chars < section["min_chars"]:
                add("min_chars", "warning", first["line"],
                    ">= %d 字符" % section["min_chars"], "%d 字符" % chars,
                    "章节「%s」正文过短" % label)

    # 章节出现顺序
    if contract["require_order"]:
        found_required = [
            (section, first) for section, first in matched
            if section["required"] and first is not None
        ]
        if len(found_required) > 1:
            expected_order = " → ".join(_section_label(section) for section, _ in found_required)
            max_line = found_required[0][1]["line"]
            max_label = _section_label(found_required[0][0])
            for section, first in found_required[1:]:
                label = _section_label(section)
                if first["line"] < max_line:
                    add("section_order", "error", first["line"], expected_order,
                        "%s 在第 %d 行，早于 %s 的第 %d 行" % (label, first["line"], max_label, max_line),
                        "必需章节出现顺序与契约声明不一致")
                else:
                    max_line = first["line"]
                    max_label = label

    # 空章节
    if contract["forbid_empty_sections"]:
        for pos, heading in enumerate(headings):
            chars = _section_body_chars(lines, headings, pos)
            if chars == 0:
                add("empty_section", "warning", heading["line"], "章节正文非空", "0 字符",
                    "章节「%s」正文为空" % (heading["text"] or "无标题"))

    # frontmatter 必填键
    for key in contract["required_frontmatter"]:
        if key not in frontmatter or _frontmatter_value_empty(frontmatter[key]):
            add("frontmatter_missing", "error", 0, key, "缺失或为空",
                "frontmatter 缺少必填键或值为空：%s" % key)

    # 正文总字数
    if contract["min_body_chars"] > 0:
        total = _doc_body_chars(lines, headings, body_start)
        if total < contract["min_body_chars"]:
            add("body_too_short", "warning", 0, ">= %d 字符" % contract["min_body_chars"],
                "%d 字符" % total, "正文总字数不足")

    violations.sort(key=lambda item: (item["line"], item["code"], item["message"]))
    return violations


# ---------------------------------------------------------------- 输入收集与报告

def parse_exts(raw):
    exts = []
    for token in raw.split(","):
        token = token.strip().lower()
        if not token:
            continue
        if not token.startswith("."):
            token = "." + token
        if token not in exts:
            exts.append(token)
    if not exts:
        raise UserError("--ext 至少需要一个扩展名")
    return tuple(exts)


def _is_ignored(rel_path, patterns):
    rel_posix = rel_path.as_posix()
    name = rel_path.name
    for pattern in patterns:
        if fnmatch.fnmatch(rel_posix, pattern) or fnmatch.fnmatch(name, pattern):
            return True
    return False


def collect_targets(path_arg, recursive, exts, ignores):
    p = Path(path_arg)
    if not p.exists():
        raise UserError("输入路径不存在：%s" % path_arg)
    if p.is_file():
        if p.suffix.lower() not in exts:
            raise UserError("输入文件不是受支持的 Markdown（%s）：%s" % (", ".join(exts), path_arg))
        return [(p, p.name)]
    if not p.is_dir():
        raise UserError("输入路径既不是文件也不是目录：%s" % path_arg)

    if recursive:
        candidates = [child for child in p.rglob("*") if child.is_file()]
    else:
        candidates = [child for child in p.iterdir() if child.is_file()]
    files = []
    for child in candidates:
        if child.suffix.lower() not in exts:
            continue
        rel = child.relative_to(p)
        if _is_ignored(rel, ignores):
            continue
        files.append((child, rel.as_posix()))
    if not files:
        try:
            is_empty = not any(p.iterdir())
        except OSError:
            is_empty = False
        if is_empty:
            raise UserError("输入目录为空：%s" % path_arg)
        raise UserError("目录中未找到匹配的 Markdown 文件：%s" % path_arg)
    files.sort(key=lambda pair: pair[1])
    return files


def analyze(contract_path, target_path, recursive, ext_raw, ignores):
    contract = load_contract(contract_path)
    exts = parse_exts(ext_raw)
    targets = collect_targets(target_path, recursive, exts, ignores)
    docs = []
    for file_path, rel_path in targets:
        try:
            raw = file_path.read_bytes()
        except OSError as exc:
            sys.stderr.write("[警告] 读取失败，已跳过：%s（%s）\n" % (rel_path, exc))
            continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            sys.stderr.write("[警告] 非 UTF-8 文件，已跳过：%s\n" % rel_path)
            continue
        violations = check_document(text, rel_path, contract)
        docs.append({
            "path": rel_path,
            "ok": not any(v["level"] == "error" for v in violations),
            "violations": violations,
        })
    docs.sort(key=lambda item: item["path"])
    all_violations = []
    for doc in docs:
        all_violations.extend(doc["violations"])
    error_count = sum(1 for v in all_violations if v["level"] == "error")
    warning_count = sum(1 for v in all_violations if v["level"] == "warning")
    return {
        "contract": contract["name"],
        "checked": len(docs),
        "compliant": all(doc["ok"] for doc in docs),
        "violations": all_violations,
        "docs": docs,
        "summary": {"error": error_count, "warning": warning_count},
    }


def format_human(report):
    lines = ["契约：%s" % report["contract"]]
    for doc in report["docs"]:
        lines.append("%s：%s" % (doc["path"], "合规" if doc["ok"] else "不合规"))
        for v in doc["violations"]:
            lines.append("  [%s] %s 第 %d 行：%s（期望：%s；实际：%s）"
                         % (v["level"], v["code"], v["line"], v["message"], v["expected"], v["actual"]))
    lines.append("汇总：检查 %d 篇，错误 %d，警告 %d，%s"
                 % (report["checked"], report["summary"]["error"], report["summary"]["warning"],
                    "全部合规" if report["compliant"] else "存在违规"))
    return "\n".join(lines)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="doc_contract.py",
        description="文档契约合规检查：按契约 JSON 校验必需章节、标题层级、frontmatter 与正文约束。",
    )
    parser.add_argument("contract", help="契约 JSON 文件")
    parser.add_argument("path", help="单个 .md 文件或目录")
    parser.add_argument("--recursive", action="store_true", help="目录递归扫描")
    parser.add_argument("--ext", default=DEFAULT_EXTS, help="扩展名列表，逗号分隔（默认 .md,.markdown）")
    parser.add_argument("--ignore", action="append", default=[], metavar="GLOB", help="忽略匹配 GLOB 的文件，可重复")
    parser.add_argument("--strict", action="store_true", help="存在任意 error 违规时退出码 2")
    parser.add_argument("--fail-on-warning", action="store_true", help="存在任意违规（含 warning）时退出码 2")
    parser.add_argument("--json", action="store_true", help="stdout 输出单行 JSON，人类日志走 stderr")
    parser.add_argument("--report", metavar="FILE", help="把 JSON 报告写出到指定 UTF-8 文件")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report = analyze(args.contract, args.path, args.recursive, args.ext, args.ignore)
    except UserError as exc:
        sys.stderr.write("[错误] %s\n" % exc)
        return 1

    payload = json.dumps(report, ensure_ascii=False)
    if args.report:
        report_path = Path(args.report)
        try:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(payload + "\n", encoding="utf-8")
        except OSError as exc:
            sys.stderr.write("[错误] 写入报告失败：%s\n" % exc)
            return 1

    human = format_human(report)
    if args.json:
        print(payload)
        sys.stderr.write(human + "\n")
    else:
        print(human)

    has_error = report["summary"]["error"] > 0
    has_any = has_error or report["summary"]["warning"] > 0
    if args.strict and has_error:
        return 2
    if args.fail_on_warning and has_any:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
