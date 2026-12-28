# -*- coding: utf-8 -*-
"""中文 Markdown 规范化：全角/弯引号/中文标点/零宽字符/空白与多空行清理。

默认只预览（打印前后 diff 摘要与行数变化），不修改原文件；
显式加 ``--apply`` 才写回原文件，或用 ``-o out.md`` 写到新路径。

用法：
    python scripts/normalize_md.py "a.md"                    # 预览
    python scripts/normalize_md.py "a.md" --apply            # 写回原文件
    python scripts/normalize_md.py "a.md" -o out.md          # 写到指定文件
    python scripts/normalize_md.py "a.md" --keep-quotes      # 保留弯引号
    python scripts/normalize_md.py "a.md" --collapse-blank   # 折叠多空行（默认开启）

退出码：0 成功；1 输入/输出错误（中文报错，不直出 traceback）。
"""
import argparse
import difflib
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


# ---------------------------------------------------------------- 规范化规则

# 零宽字符与不可见格式字符（BOM 也在此一并去除）
_ZERO_WIDTH_RE = re.compile("[\u200b\u200c\u200d\u2060\u2061\u2062\u2063\u2064\u180e\u00ad\ufeff]")

# 全角 ASCII 字母/数字 → 半角
_FULLWIDTH_ALNUM = {
    **{0xFF10 + i: 0x30 + i for i in range(10)},
    **{0xFF21 + i: 0x41 + i for i in range(26)},
    **{0xFF41 + i: 0x61 + i for i in range(26)},
}

# 全角符号 → 半角（保留中文标点 ，。；：！？ 不改）
_FULLWIDTH_PUNCT = {
    0x3000: 0x20,  # 全角空格
    0xFF08: 0x28, 0xFF09: 0x29,  # （）
    0xFF3B: 0x5B, 0xFF3D: 0x5D,  # ［］
    0xFF5B: 0x7B, 0xFF5D: 0x7D,  # ｛｝
    0xFF1C: 0x3C, 0xFF1E: 0x3E,  # ＜＞
    0xFF02: 0x22, 0xFF07: 0x27,  # ＂＇
    0xFF05: 0x25, 0xFF03: 0x23,  # ％＃
    0xFF06: 0x26, 0xFF0A: 0x2A,  # ＆＊
    0xFF0B: 0x2B, 0xFF0D: 0x2D,  # ＋－
    0xFF0F: 0x2F, 0xFF3C: 0x5C,  # ／＼
    0xFF5C: 0x7C, 0xFF1D: 0x3D,  # ｜＝
    0xFF04: 0x24, 0xFF20: 0x40,  # ＄＠
    0xFF3E: 0x5E, 0xFF3F: 0x5F,  # ＾＿
    0xFF40: 0x60, 0xFF5E: 0x7E,  # ｀～
    0xFF0E: 0x2E,  # ．
}

_FULLWIDTH_MAP = {**_FULLWIDTH_ALNUM, **_FULLWIDTH_PUNCT}

# 弯引号 → 直引号
_QUOTE_MAP = {
    0x201C: 0x22, 0x201D: 0x22, 0x201E: 0x22, 0x201F: 0x22,
    0x2018: 0x27, 0x2019: 0x27, 0x201A: 0x27, 0x201B: 0x27,
}

# 半角标点 → 中文全角标点
_CJK_PUNCT_MAP = {
    ",": "，",
    ";": "；",
    ":": "：",
    "!": "！",
    "?": "？",
}

_CJK_RANGES = (
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0x20000, 0x2A6DF),
    (0x30000, 0x3134F),
)


def _is_cjk(ch: str) -> bool:
    if not ch:
        return False
    cp = ord(ch)
    return any(lo <= cp <= hi for lo, hi in _CJK_RANGES)


def _is_ascii_word(ch: str) -> bool:
    return bool(ch) and ch.isascii() and ch.isalnum()


def _unify_cjk_punctuation(text: str) -> str:
    """把中文语境里的半角 , ; : ! ? 与句点统一成中文全角标点。

    只在标点紧邻 CJK 字符时转换，避免误伤英文句子、URL、时间与小数。
    """
    chars = list(text)
    n = len(chars)
    for i, ch in enumerate(chars):
        prev_ch = chars[i - 1] if i > 0 else ""
        next_ch = chars[i + 1] if i + 1 < n else ""
        near_cjk = _is_cjk(prev_ch) or _is_cjk(next_ch)
        if ch in _CJK_PUNCT_MAP and near_cjk:
            chars[i] = _CJK_PUNCT_MAP[ch]
        elif ch == "." and _is_cjk(prev_ch) and not _is_ascii_word(next_ch) and next_ch != ".":
            chars[i] = "。"
    return "".join(chars)


def _normalize_lines(text: str, collapse_blank: bool) -> str:
    """清理行尾空白、折叠行内连续空白与多空行。"""
    lines = text.split("\n")
    cleaned = []
    for line in lines:
        line = line.rstrip(" \t")
        m = re.match(r"^[ \t]*", line)
        indent = m.group(0) if m else ""
        rest = line[len(indent):]
        rest = re.sub(r"[ \t]{2,}", " ", rest)
        cleaned.append(indent + rest)
    text = "\n".join(cleaned)
    if collapse_blank:
        text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip("\n")
    if text:
        text += "\n"
    return text


def normalize_text(text: str, keep_quotes: bool = False,
                   collapse_blank: bool = True) -> str:
    """对文本执行中文 Markdown 规范化，返回新文本（不修改输入）。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _ZERO_WIDTH_RE.sub("", text)
    text = text.translate(_FULLWIDTH_MAP)
    if not keep_quotes:
        text = text.translate(_QUOTE_MAP)
    text = _unify_cjk_punctuation(text)
    return _normalize_lines(text, collapse_blank)


# ---------------------------------------------------------------- 差异摘要

def _diff_summary(before: str, after: str, name: str, max_lines: int = 40) -> str:
    before_lines = before.splitlines()
    after_lines = after.splitlines()
    added = sum(1 for ln in after_lines if ln not in before_lines)
    removed = sum(1 for ln in before_lines if ln not in after_lines)
    out = [
        f"行数：{len(before_lines)} -> {len(after_lines)}",
        f"变更（按整行粗计）：-{removed} +{added} 行",
    ]
    diff = list(difflib.unified_diff(
        before_lines, after_lines,
        fromfile=f"a/{name}", tofile=f"b/{name}", lineterm="",
    ))
    if diff:
        if len(diff) > max_lines:
            out.extend(diff[:max_lines])
            out.append(f"...（diff 共 {len(diff)} 行，仅显示前 {max_lines} 行）")
        else:
            out.extend(diff)
    else:
        out.append("（无内容变化）")
    return "\n".join(out)


# ---------------------------------------------------------------- CLI

def build_parser():
    p = argparse.ArgumentParser(
        prog="normalize",
        description="中文 Markdown 规范化：全角/弯引号/中文标点/零宽字符/空白与多空行清理（默认只预览）",
    )
    p.add_argument("input", help="输入 Markdown 文件")
    p.add_argument("-o", "--output", default=None, help="输出文件路径（给出则写入该文件，不改原文件）")
    p.add_argument("--apply", action="store_true", help="写回原文件（默认只预览，不写盘）")
    p.add_argument("--keep-quotes", action="store_true", help="保留弯引号 “” ‘’，不转成直引号")
    p.add_argument("--collapse-blank", dest="collapse_blank", action="store_true", default=True,
                   help="折叠多个连续空行（默认开启）")
    p.add_argument("--no-collapse-blank", dest="collapse_blank", action="store_false",
                   help="保留多个连续空行，不折叠")
    return p


def _die(msg):
    print(f"错误：{msg}", file=sys.stderr)
    return 1


def _write_text(path, content):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def main(argv=None):
    args = build_parser().parse_args(argv)

    try:
        with open(args.input, "r", encoding="utf-8") as fh:
            before = fh.read()
    except FileNotFoundError:
        return _die(f"输入文件不存在：{args.input}")
    except IsADirectoryError:
        return _die(f"输入路径是目录，不是 Markdown 文件：{args.input}")
    except UnicodeDecodeError:
        return _die(f"输入文件不是合法的 UTF-8 文本：{args.input}")
    except OSError as exc:
        return _die(f"无法读取输入文件 {args.input}：{exc}")

    after = normalize_text(before, keep_quotes=args.keep_quotes,
                           collapse_blank=args.collapse_blank)
    name = os.path.basename(args.input)
    print(_diff_summary(before, after, name))

    if args.output:
        try:
            _write_text(args.output, after)
        except OSError as exc:
            return _die(f"无法写入输出文件：{exc}")
        print(f"已写入：{args.output}")
    elif args.apply:
        try:
            _write_text(args.input, after)
        except OSError as exc:
            return _die(f"无法写回原文件：{exc}")
        print(f"已写回：{args.input}")
    else:
        print("（预览模式，未写盘；加 --apply 写回原文件，或用 -o 指定输出路径）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
