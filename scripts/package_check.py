#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""omni-md-toolkit 打包前自检（package_check）。

纯标准库实现，面向发版 / 构建镜像前的最后一道检查：
  1. pyproject.toml 元数据齐全（name / version / description / readme / license / requires-python）
  2. README.md 与 README.en.md 均存在
  3. __init__.py 的 __version__ 与 pyproject 的 version 一致
  4. 仓库内没有被跟踪的大文件（默认阈值 5MB，--max-mb 可调）

用法：
  python scripts/package_check.py
  python scripts/package_check.py --json
  python scripts/package_check.py --root . --max-mb 5
"""
import argparse
import json
import os
import re
import subprocess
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

REQUIRED_FIELDS = ("name", "version", "description", "readme", "license", "requires-python")
READMES = ("README.md", "README.en.md")


def _check(name, status, detail, fix=""):
    return {"name": name, "status": status, "detail": detail, "fix": fix}


def _strip_comment(line):
    in_str = False
    quote = ""
    out = []
    for ch in line:
        if in_str:
            out.append(ch)
            if ch == quote:
                in_str = False
        elif ch in ("'", '"'):
            in_str = True
            quote = ch
            out.append(ch)
        elif ch == "#":
            break
        else:
            out.append(ch)
    return "".join(out).strip()


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def parse_project_table(text):
    """解析 pyproject.toml 的 [project] 标量字段。

    优先用标准库 tomllib（Python 3.11+）；3.10 上退回到只识别 [project] 标量键的最小解析器。
    """
    try:
        import tomllib  # type: ignore[import-not-found]
    except Exception:
        tomllib = None
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
            project = data.get("project", {})
            if isinstance(project, dict):
                return project
        except Exception:
            return {}
    project = {}
    in_project = False
    for raw in text.splitlines():
        line = _strip_comment(raw)
        if not line:
            continue
        if line.startswith("["):
            in_project = line == "[project]"
            continue
        if not in_project or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not value or value[0] in ("[", "{"):
            continue
        project[key] = _unquote(value)
    return project


def check_pyproject_metadata(root):
    path = Path(root) / "pyproject.toml"
    if not path.is_file():
        return _check("pyproject_metadata", "FAIL", "缺少 pyproject.toml",
                      "在仓库根目录提供 pyproject.toml")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return _check("pyproject_metadata", "FAIL", f"无法读取 pyproject.toml（{exc}）",
                      "检查文件编码与权限")
    project = parse_project_table(text)
    missing = [f for f in REQUIRED_FIELDS if not str(project.get(f, "") or "").strip()]
    if missing:
        return _check("pyproject_metadata", "FAIL",
                      "缺少字段: " + ", ".join(missing),
                      "在 [project] 中补齐缺失的元数据字段")
    return _check("pyproject_metadata", "PASS",
                  "name=%s version=%s" % (project.get("name"), project.get("version")))


def check_readmes(root):
    missing = [name for name in READMES if not (Path(root) / name).is_file()]
    if missing:
        return _check("readme_files", "FAIL", "缺少: " + ", ".join(missing),
                      "补齐 README.md 与 README.en.md")
    return _check("readme_files", "PASS", "README.md、README.en.md 均存在")


def check_version_sync(root):
    pyproject = Path(root) / "pyproject.toml"
    init = Path(root) / "src" / "omni_md_toolkit" / "__init__.py"
    if not pyproject.is_file() or not init.is_file():
        return _check("version_sync", "FAIL", "缺少 pyproject.toml 或 __init__.py",
                      "确认仓库结构与包路径")
    project = parse_project_table(pyproject.read_text(encoding="utf-8"))
    pv = str(project.get("version", "") or "").strip()
    try:
        init_text = init.read_text(encoding="utf-8")
    except OSError as exc:
        return _check("version_sync", "FAIL", f"无法读取 __init__.py（{exc}）", "检查文件权限")
    m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init_text)
    iv = m.group(1) if m else ""
    if not pv:
        return _check("version_sync", "FAIL", "pyproject.toml 未定义 version",
                      "在 [project] 中补齐 version")
    if not iv:
        return _check("version_sync", "FAIL", "__init__.py 未定义 __version__",
                      "在 src/omni_md_toolkit/__init__.py 中定义 __version__")
    if pv != iv:
        return _check("version_sync", "FAIL",
                      "pyproject=%s 与 __init__=%s 不一致" % (pv, iv),
                      "将两处版本号改为一致")
    return _check("version_sync", "PASS", f"版本一致: {pv}")


def list_tracked_files(root):
    """返回仓库被跟踪文件列表（相对路径）；git 不可用或非仓库时返回 None。"""
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True, check=False,
        )
    except Exception:
        return None
    if r.returncode != 0:
        return None
    raw = r.stdout.decode("utf-8", "replace")
    return [p for p in raw.split("\0") if p]


def check_large_files(root, max_mb=5.0):
    tracked = list_tracked_files(root)
    if tracked is None:
        return _check("large_files", "FAIL", "无法枚举 git 跟踪文件（非 git 仓库或 git 不可用）",
                      "在 git 仓库根目录运行本脚本")
    limit = max_mb * 1024 * 1024
    big = []
    for rel in tracked:
        p = Path(root) / rel
        try:
            size = p.stat().st_size
        except OSError:
            continue
        if size > limit:
            big.append((rel, size))
    if big:
        detail = "超过 %.2fMB: " % max_mb + ", ".join(
            "%s (%.2fMB)" % (rel, size / (1024 * 1024)) for rel, size in big[:10]
        )
        if len(big) > 10:
            detail += " 等共 %d 个" % len(big)
        return _check("large_files", "FAIL", detail,
                      "移出仓库或改用 Git LFS / 外部下载，勿把大文件纳入版本控制")
    return _check("large_files", "PASS",
                  "跟踪文件 %d 个，均不超过 %.2fMB" % (len(tracked), max_mb))


def run_checks(root, max_mb=5.0):
    return [
        check_pyproject_metadata(root),
        check_readmes(root),
        check_version_sync(root),
        check_large_files(root, max_mb),
    ]


def _summary(checks):
    counts = {"PASS": 0, "FAIL": 0}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description="omni-md-toolkit 打包前自检")
    ap.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    ap.add_argument("--max-mb", type=float, default=5.0,
                    help="单个跟踪文件的大小上限（MB，默认 5）")
    ap.add_argument("--json", dest="json_output", action="store_true",
                    help="输出结构化 JSON 结果")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    checks = run_checks(root, args.max_mb)
    summary = _summary(checks)
    ok = summary.get("FAIL", 0) == 0

    if args.json_output:
        payload = {
            "ok": ok,
            "root": root,
            "max_mb": args.max_mb,
            "summary": {
                "pass": summary.get("PASS", 0),
                "fail": summary.get("FAIL", 0),
            },
            "checks": checks,
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    else:
        name_w = max(len(c["name"]) for c in checks)
        print(f"{'STATUS':<6} {'CHECK':<{name_w}}  DETAIL")
        for c in checks:
            line = f"{c['status']:<6} {c['name']:<{name_w}}  {c['detail']}"
            if c.get("fix") and c["status"] != "PASS":
                line += f"  |  修复: {c['fix']}"
            print(line)
        print(f"\n汇总: PASS {summary.get('PASS', 0)} / FAIL {summary.get('FAIL', 0)}")
        if ok:
            print("结论: 打包前自检通过。")
        else:
            print("结论: 存在 FAIL 项，请按上面的修复建议处理。")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
