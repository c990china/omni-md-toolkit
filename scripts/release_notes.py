# -*- coding: utf-8 -*-
"""版本一致性与发布说明：从 CHANGELOG.md 抽取版本段，并校验版本号三处一致。

用法：
  python scripts/release_notes.py                         # 最新已发布版本的发布说明
  python scripts/release_notes.py --version 1.4.0         # 指定版本
  python scripts/release_notes.py --unreleased            # [Unreleased] 段
  python scripts/release_notes.py --version 1.4.0 --json  # 结构化输出
  python scripts/release_notes.py -o notes.md             # 写入文件
  python scripts/release_notes.py --check                 # 版本一致性校验
  python scripts/release_notes.py --check --json

退出码：
  0 成功 / 版本一致    1 参数、文件、格式错误或版本不一致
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

REPO_ROOT = Path(__file__).resolve().parent.parent
SECTION_KEYS = ("added", "changed", "fixed", "removed")
SECTION_ALIASES = {
    "added": "added",
    "changed": "changed",
    "fixed": "fixed",
    "removed": "removed",
}
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEADING_RE = re.compile(r"^##(?!#)\s*(.*?)\s*$")
SUBHEADING_RE = re.compile(r"^###(?!#)\s*(.*?)\s*$")
BULLET_RE = re.compile(r"^\s*[-*]\s+(.*\S)\s*$")


class ReleaseNotesError(Exception):
    """可预期的输入 / 格式错误（干净报错，不直出 traceback）。"""


def parse_changelog(text):
    """解析 CHANGELOG，返回按出现顺序排列的版本段列表。

    每项：{"label": 标题里的版本号或 Unreleased, "date": 日期或 None,
           "raw": 原始段落文本, "sections": {added/changed/fixed/removed: []}}
    """
    lines = text.splitlines()
    sections = []
    current = None
    current_category = None

    def start_section(label, raw_heading):
        return {
            "label": label,
            "date": None,
            "heading": raw_heading,
            "body": [],
            "raw_lines": [raw_heading],
            "sections": {key: [] for key in SECTION_KEYS},
        }

    for line_no, line in enumerate(lines, start=1):
        heading = HEADING_RE.match(line)
        if heading:
            content = heading.group(1)
            label, date = parse_heading(content, line_no)
            current = start_section(label, line)
            current["date"] = date
            sections.append(current)
            current_category = None
            continue
        if current is None:
            continue
        current["raw_lines"].append(line)
        sub = SUBHEADING_RE.match(line)
        if sub:
            name = sub.group(1).strip().lower()
            if name in SECTION_ALIASES:
                current_category = SECTION_ALIASES[name]
            else:
                current_category = None
            continue
        if current_category:
            bullet = BULLET_RE.match(line)
            if bullet:
                current["sections"][current_category].append(bullet.group(1).strip())
            elif line.strip() and current["sections"][current_category] and line[:1] in (" ", "\t"):
                current["sections"][current_category][-1] += " " + line.strip()

    for sec in sections:
        sec["raw"] = "\n".join(sec.pop("raw_lines")).strip()
        sec.pop("body", None)
        sec.pop("heading", None)
    return sections


def parse_heading(content, line_no):
    """校验并拆解 `## [...] - date` 标题行，非标准标题行抛错。"""
    if not content.startswith("[") or "]" not in content:
        raise ReleaseNotesError(
            "CHANGELOG 第 %d 行标题不规范（应为 `## [x.y.z] - date` 或 `## [Unreleased]`）：%s"
            % (line_no, content))
    close = content.index("]")
    label = content[1:close].strip()
    rest = content[close + 1:].strip()
    date = None
    if rest:
        if not rest.startswith("-"):
            raise ReleaseNotesError(
                "CHANGELOG 第 %d 行标题不规范（日期前应有 `-`）：## %s" % (line_no, content))
        date = rest[1:].strip()
        if not date:
            raise ReleaseNotesError("CHANGELOG 第 %d 行标题缺少日期：## %s" % (line_no, content))

    if label == "Unreleased":
        if date is not None and not DATE_RE.match(date):
            raise ReleaseNotesError(
                "CHANGELOG 第 %d 行日期格式不规范（应为 YYYY-MM-DD）：%s" % (line_no, date))
        return label, date

    if not VERSION_RE.match(label):
        raise ReleaseNotesError(
            "CHANGELOG 第 %d 行标题不规范（版本号应为 x.y.z）：%s" % (line_no, label))
    if date is None:
        raise ReleaseNotesError(
            "CHANGELOG 第 %d 行标题缺少日期（应为 `## [%s] - YYYY-MM-DD`）" % (line_no, label))
    if not DATE_RE.match(date):
        raise ReleaseNotesError(
            "CHANGELOG 第 %d 行日期格式不规范（应为 YYYY-MM-DD）：%s" % (line_no, date))
    return label, date


def read_changelog(path):
    path = Path(path)
    if not path.is_file():
        raise ReleaseNotesError("CHANGELOG 文件不存在：%s" % path)
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ReleaseNotesError("读取 CHANGELOG 失败：%s（%s）" % (path, exc))
    except UnicodeDecodeError as exc:
        raise ReleaseNotesError("CHANGELOG 不是合法 UTF-8：%s（%s）" % (path, exc))


def section_is_empty(sec):
    return not any(sec["sections"][key] for key in SECTION_KEYS)


def pick_section(sections, version=None, unreleased=False):
    if unreleased and version is not None:
        raise ReleaseNotesError("--version 与 --unreleased 不能同时使用")
    if unreleased:
        for sec in sections:
            if sec["label"] == "Unreleased":
                return sec
        raise ReleaseNotesError("CHANGELOG 中没有 [Unreleased] 段")
    if version is not None:
        for sec in sections:
            if sec["label"] == version:
                return sec
        available = [s["label"] for s in sections if s["label"] != "Unreleased"]
        raise ReleaseNotesError(
            "CHANGELOG 中不存在版本 %s（可用：%s）" % (version, ", ".join(available) or "无"))
    for sec in sections:
        if sec["label"] != "Unreleased":
            return sec
    raise ReleaseNotesError("CHANGELOG 中没有已发布版本段")


def latest_released_version(sections):
    for sec in sections:
        if sec["label"] != "Unreleased":
            return sec
    return None


def section_to_json(sec):
    if section_is_empty(sec):
        raise ReleaseNotesError("版本段 %s 为空（没有任何 Added/Changed/Fixed/Removed 条目）"
                                % sec["label"])
    return {
        "version": sec["label"],
        "date": sec["date"],
        "sections": {key: list(sec["sections"][key]) for key in SECTION_KEYS},
    }


def read_version_file(path, pattern, label):
    path = Path(path)
    if not path.is_file():
        raise ReleaseNotesError("%s 文件不存在：%s" % (label, path))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ReleaseNotesError("读取 %s 失败：%s（%s）" % (label, path, exc))
    except UnicodeDecodeError as exc:
        raise ReleaseNotesError("%s 不是合法 UTF-8：%s（%s）" % (label, path, exc))
    m = pattern.search(text)
    if not m:
        raise ReleaseNotesError("%s 中找不到版本号：%s" % (label, path))
    return m.group(1).strip()


def check_versions(changelog_path, pyproject_path, init_path):
    """校验 pyproject / __init__ / CHANGELOG 最新已发布版本三者一致，返回结构化结果。"""
    pyproject = read_version_file(
        pyproject_path, re.compile(r'^version\s*=\s*["\']([^"\']+)["\']', re.M), "pyproject.toml")
    init = read_version_file(
        init_path, re.compile(r'''^__version__\s*=\s*["']([^"']+)["']''', re.M), "__init__.py")
    sections = parse_changelog(read_changelog(changelog_path))
    latest = latest_released_version(sections)
    changelog = latest["label"] if latest else None

    versions = {
        "pyproject": pyproject,
        "init": init,
        "changelog": changelog,
    }
    differences = []
    if changelog is None:
        differences.append({
            "source": "changelog",
            "expected": pyproject,
            "actual": None,
            "message": "CHANGELOG 缺少已发布版本段",
        })
    else:
        for key in ("pyproject", "init", "changelog"):
            if versions[key] != pyproject:
                differences.append({
                    "source": key,
                    "expected": pyproject,
                    "actual": versions[key],
                    "message": "%s (%s) 与 pyproject.toml (%s) 不一致"
                               % (key, versions[key], pyproject),
                })
    return {
        "consistent": not differences,
        "versions": versions,
        "differences": differences,
    }


def format_check_text(result):
    lines = []
    versions = result["versions"]
    lines.append("pyproject.toml : %s" % versions["pyproject"])
    lines.append("__init__.py    : %s" % versions["init"])
    lines.append("CHANGELOG      : %s" % (versions["changelog"] or "<缺失>"))
    if result["consistent"]:
        lines.append("版本一致：%s" % versions["pyproject"])
    else:
        lines.append("版本不一致：")
        for diff in result["differences"]:
            lines.append("  - %s" % diff["message"])
    return "\n".join(lines)


def default_paths():
    return (
        REPO_ROOT / "CHANGELOG.md",
        REPO_ROOT / "pyproject.toml",
        REPO_ROOT / "src" / "omni_md_toolkit" / "__init__.py",
    )


def write_output(text, output_path):
    if not output_path:
        print(text)
        return
    path = Path(output_path)
    parent = path.parent
    if parent and not parent.exists():
        raise ReleaseNotesError("输出目录不存在：%s" % parent)
    try:
        path.write_text(text + "\n", encoding="utf-8")
    except OSError as exc:
        raise ReleaseNotesError("写入输出文件失败：%s（%s）" % (path, exc))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="release_notes.py",
        description="从 CHANGELOG.md 抽取发布说明，或校验版本号三处一致（不实际发版）。",
    )
    parser.add_argument("--version", help="指定版本号（x.y.z），省略取最新已发布版本")
    parser.add_argument("--unreleased", action="store_true", help="抽取 [Unreleased] 段")
    parser.add_argument("-o", "--output", help="写入文件（默认输出到 stdout）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--check", action="store_true",
                        help="校验 pyproject / __init__ / CHANGELOG 版本一致")
    parser.add_argument("--changelog", help="CHANGELOG 路径（默认仓库根目录）")
    parser.add_argument("--pyproject", help="pyproject.toml 路径")
    parser.add_argument("--init", dest="init_path", help="__init__.py 路径")
    args = parser.parse_args(argv)

    default_changelog, default_pyproject, default_init = default_paths()
    changelog_path = Path(args.changelog) if args.changelog else default_changelog

    try:
        if args.check:
            if args.version or args.unreleased or args.output:
                raise ReleaseNotesError("--check 不能与 --version / --unreleased / -o 同时使用")
            result = check_versions(
                changelog_path,
                Path(args.pyproject) if args.pyproject else default_pyproject,
                Path(args.init_path) if args.init_path else default_init,
            )
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(format_check_text(result))
            return 0 if result["consistent"] else 1

        sections = parse_changelog(read_changelog(changelog_path))
        sec = pick_section(sections, args.version, args.unreleased)
        if args.json:
            data = section_to_json(sec)
            write_output(json.dumps(data, ensure_ascii=False, indent=2), args.output)
        else:
            if section_is_empty(sec):
                raise ReleaseNotesError(
                    "版本段 %s 为空（没有任何 Added/Changed/Fixed/Removed 条目）" % sec["label"])
            write_output(sec["raw"], args.output)
        return 0
    except ReleaseNotesError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
