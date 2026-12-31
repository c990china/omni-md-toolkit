# -*- coding: utf-8 -*-
"""入库前脱敏（redact）：扫描 Markdown 中的密钥与个人信息并打码。

用法：
    python scripts/redact_md.py input.md                 # 默认预览，只打印报告，不写文件
    python scripts/redact_md.py input.md --apply         # 就地写回
    python scripts/redact_md.py input.md --apply --backup
    python scripts/redact_md.py input.md --json
    python scripts/redact_md.py input.md --region cn --mask partial

退出码：0 成功；1 输入/输出错误（文件不存在、非法 UTF-8、参数非法等），中文报错不直出 traceback。
"""
import argparse
import io
import json
import os
import re
import shutil
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

KIND_AWS = "aws_key"
KIND_GITHUB = "github_token"
KIND_OPENAI = "openai_key"
KIND_PRIVATE_KEY = "private_key"
KIND_BEARER = "bearer_token"
KIND_CREDENTIAL = "credential"
KIND_EMAIL = "email"
KIND_CN_ID = "cn_id"
KIND_CN_PHONE = "cn_phone"
KIND_BANK_CARD = "bank_card"

_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK = "10X98765432"


def cn_id_valid(value):
    """18 位身份证号校验位校验（GB 11643-1999）。"""
    value = value.strip()
    if len(value) != 18:
        return False
    body = value[:17]
    if not body.isdigit():
        return False
    total = sum(int(ch) * w for ch, w in zip(body, _ID_WEIGHTS))
    return _ID_CHECK[total % 11].upper() == value[17].upper()


def luhn_valid(value):
    """银行卡号 Luhn 校验；要求 16–19 位数字（允许空格/连字符分隔）。"""
    digits = [ch for ch in value if ch.isdigit()]
    if len(digits) < 16 or len(digits) > 19:
        return False
    total = 0
    parity = len(digits) % 2
    for i, ch in enumerate(digits):
        d = ord(ch) - 48
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


# 规则顺序即优先级：先命中的范围归该 kind，后续与之重叠的候选项忽略
RULES = (
    (KIND_AWS, re.compile(r"(?<![A-Z0-9])AKIA[0-9A-Z]{16}(?![A-Z0-9])"), None),
    (KIND_GITHUB, re.compile(
        r"(?<![A-Za-z0-9_])(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})(?![A-Za-z0-9_])"), None),
    (KIND_OPENAI, re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}"), None),
    (KIND_BEARER, re.compile(
        r"Authorization\s*:\s*Bearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE), None),
    (KIND_CREDENTIAL, re.compile(
        r"(?<![A-Za-z0-9_])(?:password|passwd|secret|api_key)\s*=\s*"
        r"(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'<>]+)", re.IGNORECASE), None),
    (KIND_EMAIL, re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), None),
    (KIND_CN_ID, re.compile(
        r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
        r"\d{3}[\dXx](?!\d)"), cn_id_valid),
    (KIND_CN_PHONE, re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), None),
    (KIND_BANK_CARD, re.compile(r"(?<!\d)\d(?:[ -]?\d){15,18}(?!\d)"), luhn_valid),
)

_PK_BEGIN = re.compile(r"-----BEGIN [A-Za-z0-9 ]*PRIVATE KEY-----")
_PK_END = re.compile(r"-----END [A-Za-z0-9 ]*PRIVATE KEY-----")


def mask_value(text, kind, mask_mode):
    """生成掩码替换文本。full: [REDACTED:KIND]；partial: 保留首尾各 2–4 位。"""
    if mask_mode == "full":
        return "[REDACTED:%s]" % kind.upper()
    n = len(text)
    keep = 4 if n >= 12 else 2
    if n <= keep * 2:
        keep = max(1, n // 4)
    return text[:keep] + "***" + text[-keep:]


def scan_line(line, region, mask_mode):
    """返回 (改写后的行, 该行命中列表)；命中为 dict(kind,line,col,masked)。"""
    chosen = []
    taken = []
    for kind, rx, validator in RULES:
        if kind == KIND_CN_PHONE and region != "cn":
            continue
        for m in rx.finditer(line):
            start, end = m.span()
            if any(not (end <= ts or start >= te) for ts, te in taken):
                continue
            if validator is not None and not validator(m.group(0)):
                continue
            taken.append((start, end))
            chosen.append((start, end, kind, m.group(0)))
    if not chosen:
        return line, []
    chosen.sort(key=lambda item: item[0])
    pieces = []
    hits = []
    pos = 0
    for start, end, kind, original in chosen:
        masked = mask_value(original, kind, mask_mode)
        hits.append({"kind": kind, "line": 0, "col": start + 1, "masked": masked})
        pieces.append(line[pos:start])
        pieces.append(masked)
        pos = end
    pieces.append(line[pos:])
    return "".join(pieces), hits


def process_lines(lines, region="global", mask="full", emit=None):
    """流式处理文本行，返回全部命中列表；emit 非空时写出改写后的每一行。"""
    hits = []
    line_no = 0
    pk_active = False
    pk_text = ""
    pk_prefix = ""
    pk_line = 0
    pk_col = 0
    for raw in lines:
        line_no += 1
        body = raw.rstrip("\r\n")
        ending = raw[len(body):]

        if pk_active:
            end_match = _PK_END.search(body)
            if end_match is None:
                pk_text += raw
                continue
            pk_text += body[:end_match.end()]
            suffix = body[end_match.end():]
            masked = mask_value(pk_text, KIND_PRIVATE_KEY, mask)
            hits.append({"kind": KIND_PRIVATE_KEY, "line": pk_line,
                         "col": pk_col, "masked": masked})
            if emit is not None:
                emit(pk_prefix + masked + suffix + ending)
            pk_active = False
            pk_text = ""
            pk_prefix = ""
            continue

        begin_match = _PK_BEGIN.search(body)
        if begin_match is not None:
            end_match = _PK_END.search(body, begin_match.end())
            if end_match is not None:
                original = body[begin_match.start():end_match.end()]
                masked = mask_value(original, KIND_PRIVATE_KEY, mask)
                hits.append({"kind": KIND_PRIVATE_KEY, "line": line_no,
                             "col": begin_match.start() + 1, "masked": masked})
                out_line = body[:begin_match.start()] + masked + body[end_match.end():]
                if emit is not None:
                    emit(out_line + ending)
            else:
                pk_active = True
                pk_prefix = body[:begin_match.start()]
                pk_text = body[begin_match.start():] + ending
                pk_line = line_no
                pk_col = begin_match.start() + 1
            continue

        out_body, line_hits = scan_line(body, region, mask)
        for h in line_hits:
            h["line"] = line_no
        hits.extend(line_hits)
        if emit is not None:
            emit(out_body + ending)

    if pk_active:
        masked = mask_value(pk_text, KIND_PRIVATE_KEY, mask)
        hits.append({"kind": KIND_PRIVATE_KEY, "line": pk_line,
                     "col": pk_col, "masked": masked})
        if emit is not None:
            emit(pk_prefix + masked + "\n")

    hits.sort(key=lambda h: (h["line"], h["col"]))
    return hits


def redact_markdown(text, region="global", mask="full"):
    """对内存字符串脱敏，返回 (改写后的文本, 命中列表)。"""
    out = []
    hits = process_lines(io.StringIO(text), region=region, mask=mask, emit=out.append)
    return "".join(out), hits


def build_parser():
    p = argparse.ArgumentParser(
        prog="redact",
        description="入库前脱敏：扫描 Markdown 中的密钥与个人信息并打码（默认只预览，--apply 才写盘）",
    )
    p.add_argument("input", help="输入 Markdown 文件")
    p.add_argument("--apply", action="store_true", help="就地写回（默认只预览，不写文件）")
    p.add_argument("--backup", action="store_true", help="--apply 时先备份原文件为 <文件>.bak")
    p.add_argument("--json", action="store_true", help="输出 JSON 报告")
    p.add_argument("--mask", default="full", choices=["full", "partial"],
                   help="掩码方式：full（默认，[REDACTED:KIND]）/ partial（保留首尾各 2-4 位）")
    p.add_argument("--region", default="global", choices=["global", "cn"],
                   help="地区规则：cn 时启用中国手机号检测（默认 global）")
    return p


def _die(msg):
    print("错误：%s" % msg, file=sys.stderr)
    return 1


def _read_process(path, region, mask, emit):
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return process_lines(fh, region=region, mask=mask, emit=emit)


def main(argv=None):
    args = build_parser().parse_args(argv)

    if not os.path.exists(args.input):
        return _die("输入文件不存在：%s" % args.input)
    if not os.path.isfile(args.input):
        return _die("输入路径不是文件：%s" % args.input)

    tmp_path = None
    try:
        if args.apply:
            tmp_path = args.input + ".redact.tmp"
            out_fh = open(tmp_path, "w", encoding="utf-8", newline="")
            try:
                hits = _read_process(args.input, args.region, args.mask, out_fh.write)
            finally:
                out_fh.close()
            if hits:
                if args.backup:
                    shutil.copyfile(args.input, args.input + ".bak")
                    shutil.copymode(args.input, args.input + ".bak")
                shutil.copymode(args.input, tmp_path)
                os.replace(tmp_path, args.input)
                tmp_path = None
            else:
                os.remove(tmp_path)
                tmp_path = None
        else:
            hits = _read_process(args.input, args.region, args.mask, None)
    except UnicodeDecodeError:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return _die("输入文件不是合法的 UTF-8 文本：%s" % args.input)
    except OSError as exc:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return _die("处理失败 %s：%s" % (args.input, exc))

    if args.json:
        report = {"file": args.input, "hits": hits, "total": len(hits)}
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 0

    if not hits:
        print("未发现敏感信息：%s" % args.input)
        return 0

    print("文件：%s" % args.input)
    for h in hits:
        print("  第 %d 行 第 %d 列  %s  ->  %s" % (h["line"], h["col"], h["kind"], h["masked"]))
    print("共命中 %d 处" % len(hits))
    if args.apply:
        print("已就地脱敏：%s%s" % (args.input, "（已备份 .bak）" if args.backup else ""))
    else:
        print("预览模式，未写回文件（加 --apply 就地写回）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
