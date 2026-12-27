# -*- coding: utf-8 -*-
"""omni-md-toolkit 环境自检（doctor）。

检查 Python 版本、关键依赖、markitdown 版本、Windows Word COM（仅 win）、
当前目录可写性，并以 PASS / WARN / FAIL 表格输出修复建议。
--json 输出结构化结果；有 FAIL 退出码 1，仅 WARN 退出码 0。

用法：
  python scripts/doctor.py
  python scripts/doctor.py --json
"""
import argparse
import importlib
import importlib.metadata
import json
import os
import platform
import re
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

MIN_PYTHON = (3, 10)
MAX_PYTHON_EXCLUSIVE = (3, 15)
MIN_MARKITDOWN = (0, 1, 7)

# (检查项名, import 名, 修复命令)
DEPENDENCIES = [
    ("markitdown", "markitdown", 'pip install "markitdown[all]>=0.1.7"'),
    ("python-docx", "docx", "pip install python-docx"),
    ("python-pptx", "pptx", "pip install python-pptx"),
    ("PyMuPDF (fitz)", "fitz", "pip install PyMuPDF"),
    ("pandas", "pandas", "pip install pandas"),
    ("openpyxl", "openpyxl", "pip install openpyxl"),
    ("beautifulsoup4", "bs4", "pip install beautifulsoup4"),
    ("lxml", "lxml", "pip install lxml"),
    ("mobi", "mobi", "pip install mobi"),
]


def _check(name, status, detail, fix=""):
    return {"name": name, "status": status, "detail": detail, "fix": fix}


def check_python_version(version_info=None):
    vi = version_info or sys.version_info
    v = (vi[0], vi[1], vi[2] if len(vi) > 2 else 0)
    detail = "%d.%d.%d" % v
    ok = (v[0], v[1]) >= MIN_PYTHON and (v[0], v[1]) < MAX_PYTHON_EXCLUSIVE
    if ok:
        return _check("python_version", "PASS", detail)
    return _check(
        "python_version", "FAIL",
        "%s（要求 3.10–3.14）" % detail,
        "安装 Python 3.10–3.14：https://www.python.org/downloads/",
    )


def check_dependencies():
    checks = []
    for label, module_name, fix in DEPENDENCIES:
        try:
            importlib.import_module(module_name)
            checks.append(_check("dep_%s" % module_name, "PASS", "%s 可导入" % label))
        except Exception as e:
            checks.append(_check("dep_%s" % module_name, "FAIL",
                                 "%s 无法导入（%s）" % (label, e), fix))
    return checks


def _parse_version(text):
    m = re.match(r"\s*(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def check_markitdown_version():
    try:
        ver = importlib.metadata.version("markitdown")
    except Exception:
        return _check("markitdown_version", "WARN", "无法读取 markitdown 版本",
                      'pip install "markitdown[all]>=0.1.7"')
    parsed = _parse_version(ver)
    if parsed and parsed < MIN_MARKITDOWN:
        return _check("markitdown_version", "WARN",
                      "%s（要求 >= 0.1.7）" % ver,
                      'pip install -U "markitdown[all]>=0.1.7"')
    return _check("markitdown_version", "PASS", ver)


def check_word_com():
    if os.name != "nt":
        return _check("word_com", "PASS", "非 Windows，跳过")
    try:
        import win32com.client  # noqa: F401
        import pythoncom  # noqa: F401
    except Exception:
        return _check("word_com", "WARN", "pywin32 未安装（旧版 .doc 转换不可用）",
                      "pip install pywin32")
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Word.Application"):
            pass
        return _check("word_com", "PASS", "Word COM 可用")
    except Exception:
        return _check("word_com", "WARN", "未检测到 Microsoft Word（COM 未注册）",
                      "安装 Microsoft Word（仅旧版 .doc 转换需要，不影响其他格式）")


def check_cwd_writable():
    cwd = os.getcwd()
    try:
        fd, probe = tempfile.mkstemp(prefix=".omdt_doctor_", dir=cwd)
        os.close(fd)
        os.remove(probe)
        return _check("cwd_writable", "PASS", cwd)
    except Exception as e:
        return _check("cwd_writable", "FAIL", "%s 不可写（%s）" % (cwd, e),
                      "切换到可写目录，或检查当前目录权限")


def run_checks():
    checks = [check_python_version()]
    checks.extend(check_dependencies())
    checks.append(check_markitdown_version())
    checks.append(check_word_com())
    checks.append(check_cwd_writable())
    return checks


def _summary(checks):
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description="omni-md-toolkit 环境自检")
    ap.add_argument("--json", dest="json_output", action="store_true",
                    help="输出结构化的 JSON 结果")
    args = ap.parse_args(argv)

    checks = run_checks()
    summary = _summary(checks)
    ok = summary.get("FAIL", 0) == 0

    if args.json_output:
        payload = {
            "ok": ok,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cwd": os.getcwd(),
            "summary": {
                "pass": summary.get("PASS", 0),
                "warn": summary.get("WARN", 0),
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
        print(f"\n汇总: PASS {summary.get('PASS', 0)} / WARN {summary.get('WARN', 0)} / "
              f"FAIL {summary.get('FAIL', 0)}")
        if not ok:
            print("结论: 存在 FAIL 项，请按上面的修复建议处理。")
        elif summary.get("WARN", 0):
            print("结论: 无 FAIL 项，有 WARN 可忽略或按建议处理。")
        else:
            print("结论: 环境正常。")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
