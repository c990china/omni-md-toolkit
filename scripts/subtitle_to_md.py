# -*- coding: utf-8 -*-
"""SRT / WebVTT 字幕 -> Markdown。

- 解析时间轴与文本；默认输出带时间戳的清单
- ``--merge-gap SEC``：把相邻间隔小于阈值的字幕合并成段落（便于阅读 / RAG）
- 清理重复行、去除 HTML 标签与样式（``<i>`` / ``<font ...>`` / ``{\\an8}`` 等）
- 纯标准库实现

用法：

    python scripts/subtitle_to_md.py <in.srt|vtt> [-o out.md] [--merge-gap 1.5]
"""
import argparse
import html
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def die(msg):
    print("错误：%s" % msg, file=sys.stderr)
    return 1


TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2})(?::(\d{2}))?[.,](\d{1,3})\s*-->\s*"
    r"(\d{1,2}):(\d{2})(?::(\d{2}))?[.,](\d{1,3})")
TAG_RE = re.compile(r"<[^>]+>")
ASS_RE = re.compile(r"\{\\[^}]*\}")


def parse_time(h, m, s, ms):
    h = int(h)
    m = int(m)
    s = int(s) if s else 0
    frac = ms.ljust(3, "0")[:3]
    return h * 3600 + m * 60 + s + int(frac) / 1000.0


def parse_time_line(line):
    m = TIME_RE.search(line)
    if not m:
        return None
    g = m.groups()
    start = parse_time(g[0], g[1], g[2], g[3])
    end = parse_time(g[4], g[5], g[6], g[7])
    return start, end


def clean_text(text):
    text = TAG_RE.sub("", text)
    text = ASS_RE.sub("", text)
    text = html.unescape(text)
    text = text.replace("\u00a0", " ")
    return re.sub(r"[ \t]+", " ", text).strip()


def read_text(path):
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def parse_subtitles(text):
    """返回 [(start, end, text)]，按出现顺序；自动跳过 SRT 序号 / VTT NOTE / STYLE 块。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", text)
    cues = []
    for block in blocks:
        lines = [ln for ln in block.split("\n")]
        # 找到时间轴行
        ti = None
        for i, ln in enumerate(lines):
            if "-->" in ln and parse_time_line(ln):
                ti = i
                break
        if ti is None:
            continue
        start, end = parse_time_line(lines[ti])
        body_lines = lines[ti + 1:]
        cleaned = []
        for ln in body_lines:
            c = clean_text(ln)
            if c and (not cleaned or c != cleaned[-1]):
                cleaned.append(c)
        if not cleaned:
            continue
        cue_text = " ".join(cleaned).strip()
        cues.append((start, end, cue_text))
    return cues


def fmt_ts(sec):
    sec = max(0.0, sec)
    total = int(sec)
    ms = int(round((sec - total) * 1000))
    if ms == 1000:
        total += 1
        ms = 0
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return "%02d:%02d:%02d.%03d" % (h, m, s, ms)


def fmt_short(sec):
    sec = max(0.0, sec)
    total = int(sec)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return "%02d:%02d:%02d" % (h, m, s)
    return "%02d:%02d" % (m, s)


def to_markdown(cues, merge_gap=None):
    if not cues:
        return ""
    lines = []
    if merge_gap is None:
        for start, end, text in cues:
            lines.append("- `[%s - %s]` %s" % (fmt_ts(start), fmt_ts(end), text))
        return "\n".join(lines).strip() + "\n"

    groups = []
    cur_start, cur_end, cur_texts = cues[0]
    for start, end, text in cues[1:]:
        gap = start - cur_end
        if gap < merge_gap:
            cur_texts = _join_texts(cur_texts, text)
            cur_end = max(cur_end, end)
        else:
            groups.append((cur_start, cur_end, cur_texts))
            cur_start, cur_end, cur_texts = start, end, text
    groups.append((cur_start, cur_end, cur_texts))

    for _start, _end, text in groups:
        lines.append(text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _join_texts(a, b):
    if not a:
        return b
    if not b:
        return a
    if a.endswith(b) or b in a:
        return a
    # CJK 之间不加空格，其余加一个空格
    if _is_cjk(a[-1]) or _is_cjk(b[0]):
        return a + b
    return a + " " + b


def _is_cjk(ch):
    return "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u30ff"


def convert(path, merge_gap=None):
    try:
        text = read_text(path)
    except OSError as e:
        raise ValueError("无法读取字幕文件：%s" % e)
    cues = parse_subtitles(text)
    if not cues:
        raise ValueError("未解析到任何字幕条目（文件可能不是有效的 SRT/VTT）")
    return to_markdown(cues, merge_gap)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="subtitle_to_md",
        description="SRT / WebVTT 字幕 -> Markdown：带时间戳清单，或按间隔合并成段落")
    ap.add_argument("input", help="输入 .srt 或 .vtt 文件")
    ap.add_argument("-o", "--output", default=None, help="输出 .md（默认同名同目录）")
    ap.add_argument("--merge-gap", type=float, default=None, metavar="SEC",
                    help="相邻字幕间隔小于该秒数时合并成段落（默认不合并，输出时间戳清单）")
    args = ap.parse_args(argv)

    src = args.input
    if not os.path.isfile(src):
        return die("文件不存在：%s" % src)
    if args.merge_gap is not None and args.merge_gap < 0:
        return die("--merge-gap 不能为负数")
    out = args.output or os.path.splitext(src)[0] + ".md"

    try:
        md = convert(src, args.merge_gap)
    except Exception as e:
        return die("转换失败：%s" % e)

    try:
        with open(out, "w", encoding="utf-8") as f:
            f.write(md)
    except Exception as e:
        return die("写入失败：%s" % e)
    print("已输出：%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
