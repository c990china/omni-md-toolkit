# -*- coding: utf-8 -*-
"""编码探测与修复（纯标准库）：识别 BOM / UTF-8 / GBK 等编码并转成 UTF-8。

用法：
  python scripts/encoding_fix.py "乱码.md"                      # 转换到 stdout
  python scripts/encoding_fix.py "乱码.md" -o "修复.md"          # 写到文件
  python scripts/encoding_fix.py "乱码.md" --in-place --backup   # 就地修复并留 .bak
  python scripts/encoding_fix.py "乱码.md" --newline lf          # 统一换行（lf / crlf / keep）
  python scripts/encoding_fix.py "乱码.md" --report              # 人类可读探测报告
  python scripts/encoding_fix.py "乱码.md" --json                # 结构化报告
  python scripts/encoding_fix.py "乱码.md" --check               # 只检测，非 UTF-8 退出码 1
  python scripts/encoding_fix.py "乱码.md" --keep-bom            # 保留 BOM（默认剥离）

探测顺序：
  BOM（UTF-8 / UTF-16LE / UTF-16BE / UTF-32LE / UTF-32BE）→ UTF-8 严格校验
  → 回退候选 gb18030 / big5 / shift_jis / latin-1（按可解码性与常见字符打分，
  取最优并给出 0–1 的置信度）。含 NUL 字节且无 BOM 视为二进制，直接报「不是文本」。

退出码：
  0 成功（--check 且为 UTF-8）  1 失败 / 非 UTF-8 / 不是文本 / 无法判定  2 参数错误
"""
import argparse
import codecs
import json
import os
import shutil
import sys
import tempfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PROBE_SIZE = 256 * 1024
CHUNK_SIZE = 64 * 1024
MIN_CONFIDENCE = 0.6

BOM_TABLE = (
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xfe\xff", "utf-16-be"),
    (b"\xff\xfe", "utf-16-le"),
)
BOM_BYTES = {encoding: raw for raw, encoding in BOM_TABLE}
FALLBACK_ENCODINGS = ("gb18030", "big5", "shift_jis", "latin-1")

_FREQUENT_CJK = set(
    "的一是不了在人有我他这中大来上国个到说们为子和你地出道也时年得就那要下以生会自着"
    "去之过家学对可她里后小么心多天而能好都然没日于起还发成事只作当想看文无开手十用主"
    "行方又如前所本见经头面公同三已老从动两长知民样现分将外但身些与高意进把法此实回二"
    "理美点月明其种声全工己话儿者向情部正名定女问力机给等几很业最间新什打便位因重被走"
    "电四第门相次东政海口使教西再平真听世气信北少关并内加化由却代军产入先山五太水万市"
    "眼体别处总才场师书比住员九笑性通目华报立马命张活难神数件安表原车白应路期叫死常提"
    "感金何更反合放做系计或司利受光王果亲界及今京务制解各任至清物台象记边共风战干接它"
    "许八特觉望直服毛林题建南度统色字请交爱让认算论百吃义科怎元社术结六功指思非流每青"
)
_FREQUENT_TRAD_CJK = set(
    "這來國個說們為時會對著過學裡後麼還發當無開見經頭兩長樣現將進實點種聲話兒問機給"
    "業間電門東關並內卻產師書員華報馬張難數車應親務制臺記邊風戰乾覺遠資隊帶條變聯權傳"
    "紅決達辦運區轉輕滿識極黃德臉錢黨與從動兩體總場師書比住員為"
    "測試編碼書寫閱讀語言檔案系統資料結構網絡設計開發軟體硬體資訊處理器數據庫連結搜尋關"
    "鍵字名稱長度內容說明版本更新錯誤修正"
)


class BinaryFileError(ValueError):
    """文件含 NUL 字节且非 BOM 文本：按二进制拒收。"""


class UndetectableError(ValueError):
    """所有候选编码都不可信，无法判定。"""


def detect_bom(data):
    for raw, encoding in BOM_TABLE:
        if data.startswith(raw):
            return encoding
    return None


def _score_text(text):
    if not text:
        return 0.0
    good = 0.0
    bad = 0.0
    for ch in text:
        cp = ord(ch)
        if ch in "\r\n\t":
            good += 1.0
        elif 32 <= cp < 127:
            good += 1.0
        elif cp < 32 or 0x7F <= cp <= 0x9F:
            bad += 5.0
        elif ch in _FREQUENT_CJK or ch in _FREQUENT_TRAD_CJK:
            good += 2.5
        elif 0x4E00 <= cp <= 0x9FFF:
            good += 1.5
        elif 0x3040 <= cp <= 0x30FF:
            good += 2.0
        elif 0xFF61 <= cp <= 0xFF9F:
            # 半角片假名与 GBK 单字节区重叠，误判概率高，不给高分
            good += 0.5
        elif 0x3000 <= cp <= 0x303F or 0xFF00 <= cp <= 0xFFEF:
            good += 2.0
        elif 0x2000 <= cp <= 0x206F:
            good += 1.0
        elif 0x00A0 <= cp <= 0x024F:
            good += 1.0
        elif cp == 0xFEFF:
            bad += 5.0
        else:
            good += 0.3
    total = good + bad
    if total <= 0:
        return 0.0
    plausibility = good / total
    average = good / len(text)
    quality = 0.5 + 0.5 * min(1.0, average / 2.5)
    return max(0.0, min(1.0, plausibility * quality))


def _try_decode(sample, encoding):
    # 探测片段可能截断在多字节字符中间，依次去掉尾部 0..3 字节再试
    max_trim = min(3, len(sample) - 1)
    for trim in range(max_trim + 1):
        part = sample[:len(sample) - trim] if trim else sample
        if not part:
            continue
        try:
            return part.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def detect_newline(text):
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    if crlf == 0 and lf == 0 and cr == 0:
        return "none"
    styles = []
    if crlf:
        styles.append("crlf")
    if lf:
        styles.append("lf")
    if cr:
        styles.append("cr")
    return styles[0] if len(styles) == 1 else "mixed"


def detect_bytes(data):
    if not data:
        return {"encoding": "utf-8", "confidence": 1.0, "bom": None, "newline": "none"}
    bom = detect_bom(data)
    if bom is not None:
        body = data[len(BOM_BYTES[bom]):]
        try:
            text = body.decode(bom)
        except UnicodeDecodeError as exc:
            raise UndetectableError("BOM 声明的编码 %s 解码失败：%s" % (bom, exc))
        return {"encoding": "utf-8" if bom == "utf-8" else bom,
                "confidence": 1.0, "bom": bom, "newline": detect_newline(text)}
    if b"\x00" in data:
        raise BinaryFileError("不是文本：检测到 NUL 字节（疑似二进制文件）")
    try:
        text = data.decode("utf-8")
        return {"encoding": "utf-8", "confidence": 1.0, "bom": None,
                "newline": detect_newline(text)}
    except UnicodeDecodeError:
        pass
    best_encoding = None
    best_score = -1.0
    best_text = None
    for encoding in FALLBACK_ENCODINGS:
        text = _try_decode(data, encoding)
        if text is None:
            continue
        score = _score_text(text)
        if encoding == "shift_jis" and any(0x3040 <= ord(c) <= 0x30FF for c in text):
            score = min(1.0, score + 0.05)
        if score > best_score:
            best_score = score
            best_encoding = encoding
            best_text = text
    if best_encoding is None or best_score < MIN_CONFIDENCE:
        raise UndetectableError("无法判定编码（候选编码置信度均不足）")
    return {"encoding": best_encoding, "confidence": round(best_score, 3),
            "bom": None, "newline": detect_newline(best_text or "")}


def _is_valid_utf8_stream(path):
    decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(CHUNK_SIZE)
                if not chunk:
                    decoder.decode(b"", final=True)
                    return True
                decoder.decode(chunk, final=False)
    except UnicodeDecodeError:
        return False


def detect_file(path):
    size = os.path.getsize(path)
    if size == 0:
        return {"encoding": "utf-8", "confidence": 1.0, "bom": None, "newline": "none"}
    with open(path, "rb") as fh:
        probe = fh.read(PROBE_SIZE)
    bom = detect_bom(probe)
    if bom is not None:
        body = probe[len(BOM_BYTES[bom]):]
        text = body.decode(bom, errors="ignore")
        return {"encoding": "utf-8" if bom == "utf-8" else bom,
                "confidence": 1.0, "bom": bom, "newline": detect_newline(text)}
    if b"\x00" in probe:
        raise BinaryFileError("不是文本：检测到 NUL 字节（疑似二进制文件）")
    if size <= PROBE_SIZE:
        return detect_bytes(probe)
    if _is_valid_utf8_stream(path):
        text = probe.decode("utf-8", errors="ignore")
        return {"encoding": "utf-8", "confidence": 1.0, "bom": None,
                "newline": detect_newline(text)}
    # 大文件回退：只在探测片段上打分，转换阶段仍严格流式解码校验
    return detect_bytes(probe.replace(b"\x00", b"") or b"?")


def _normalize_newlines(text, target, pending_cr):
    if target == "keep":
        return text, False
    if pending_cr:
        text = "\r" + text
        pending_cr = False
    if text.endswith("\r"):
        pending_cr = True
        text = text[:-1]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if target == "crlf":
        text = text.replace("\n", "\r\n")
    return text, pending_cr


def iter_converted_chunks(src_path, encoding, bom, strip_bom, newline):
    if bom is not None and not strip_bom:
        yield BOM_BYTES["utf-8"]
    decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
    bom_len = len(BOM_BYTES[bom]) if bom else 0
    pending_cr = False
    with open(src_path, "rb") as fh:
        first = True
        while True:
            chunk = fh.read(CHUNK_SIZE)
            if first and bom_len:
                chunk = chunk[bom_len:]
                first = False
            last = not chunk
            text = decoder.decode(chunk, final=last)
            text, pending_cr = _normalize_newlines(text, newline, pending_cr)
            if text:
                yield text.encode("utf-8")
            if last:
                break
    if pending_cr:
        yield b"\n" if newline == "lf" else b"\r\n"


def write_converted(src_path, dst_path, encoding, bom, strip_bom, newline):
    parent = os.path.dirname(os.path.abspath(dst_path)) or "."
    if not os.path.isdir(parent):
        raise FileNotFoundError("输出目录不存在：%s" % parent)
    fd, tmp_path = tempfile.mkstemp(prefix=".encoding_fix_", dir=parent)
    try:
        with os.fdopen(fd, "wb") as out:
            for piece in iter_converted_chunks(src_path, encoding, bom, strip_bom, newline):
                out.write(piece)
        # 保权限：mkstemp 默认 0600，就地覆盖时保留源文件原权限；输出为新文件时不改（源不存在则跳过）
        try:
            shutil.copymode(src_path, tmp_path)
        except OSError:
            pass
        os.replace(tmp_path, dst_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _newline_would_change(source_newline, target):
    if target == "keep" or source_newline == "none":
        return False
    if target == "lf":
        return source_newline in ("crlf", "cr", "mixed")
    return source_newline in ("lf", "cr", "mixed")


def build_report(src, detection, args):
    effective_newline = detection["newline"] if args.newline == "keep" else args.newline
    changed = (
        detection["encoding"] != "utf-8"
        or (detection["bom"] is not None and args.strip_bom)
        or _newline_would_change(detection["newline"], args.newline)
    )
    return {
        "file": src,
        "detected": detection["encoding"],
        "confidence": detection["confidence"],
        "bom": detection["bom"],
        "converted_to": None if args.check else "utf-8",
        "newline": effective_newline,
        "changed": changed,
    }


def _format_report(report):
    bom_text = report["bom"] if report["bom"] else "无"
    target = report["converted_to"] if report["converted_to"] else "（仅检测）"
    lines = [
        "文件: %s" % report["file"],
        "编码: %s（置信度 %.2f）" % (report["detected"], report["confidence"]),
        "BOM: %s" % bom_text,
        "转换: %s" % target,
        "换行: %s" % report["newline"],
        "已变更: %s" % ("是" if report["changed"] else "否"),
    ]
    return "\n".join(lines)


def _emit_report(report, args, stream):
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2), file=stream)
    elif args.report:
        print(_format_report(report), file=stream)


def _write_stdout_bytes(data):
    buf = getattr(sys.stdout, "buffer", None)
    if buf is not None:
        buf.write(data)
    else:
        sys.stdout.write(data.decode("utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="encoding_fix.py",
        description="编码探测与修复：识别 BOM / UTF-8 / GBK 等编码并转成 UTF-8（纯标准库）。",
    )
    parser.add_argument("file", help="待检测 / 转换的文件")
    parser.add_argument("-o", "--output", help="输出文件（默认写到 stdout）")
    parser.add_argument("--in-place", action="store_true", help="就地覆盖源文件")
    parser.add_argument("--backup", action="store_true", help="与 --in-place 一起生成 .bak 备份")
    parser.add_argument("--newline", choices=["lf", "crlf", "keep"], default="keep",
                        help="输出换行风格（默认 keep）")
    parser.add_argument("--strip-bom", dest="strip_bom", action="store_true", default=True,
                        help="剥离 BOM（默认开启）")
    parser.add_argument("--keep-bom", dest="strip_bom", action="store_false",
                        help="保留 BOM（输出带 UTF-8 BOM）")
    parser.add_argument("--report", action="store_true", help="输出人类可读探测报告")
    parser.add_argument("--json", action="store_true", help="输出 JSON 探测报告")
    parser.add_argument("--check", action="store_true",
                        help="只检测不转换，非 UTF-8 退出码 1")
    args = parser.parse_args(argv)

    if args.in_place and args.output:
        print("错误：--in-place 与 -o/--output 不能同时使用。", file=sys.stderr)
        return 2
    if args.backup and not args.in_place:
        print("错误：--backup 只能与 --in-place 一起使用。", file=sys.stderr)
        return 2

    src = args.file
    if not os.path.exists(src):
        print("错误：文件不存在：%s" % src, file=sys.stderr)
        return 1
    if not os.path.isfile(src):
        print("错误：不是文件：%s" % src, file=sys.stderr)
        return 1

    try:
        detection = detect_file(src)
    except (BinaryFileError, UndetectableError) as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 1
    except OSError as exc:
        print("错误：读取失败：%s" % exc, file=sys.stderr)
        return 1

    if args.check:
        report = build_report(src, detection, args)
        if args.report or args.json:
            _emit_report(report, args, sys.stdout)
        else:
            bom_text = detection["bom"] or "无"
            print("%s: %s（置信度 %.2f），BOM: %s" % (
                src, detection["encoding"], detection["confidence"], bom_text))
        return 0 if detection["encoding"] == "utf-8" else 1

    content_to_stdout = not args.in_place and not args.output
    report_stream = sys.stderr if content_to_stdout else sys.stdout
    report = build_report(src, detection, args)

    try:
        if args.in_place:
            if args.backup:
                shutil.copy2(src, src + ".bak")
            write_converted(src, src, detection["encoding"], detection["bom"],
                            args.strip_bom, args.newline)
        elif args.output:
            if os.path.isdir(args.output):
                print("错误：输出路径是目录：%s" % args.output, file=sys.stderr)
                return 1
            write_converted(src, args.output, detection["encoding"], detection["bom"],
                            args.strip_bom, args.newline)
        else:
            for piece in iter_converted_chunks(src, detection["encoding"], detection["bom"],
                                               args.strip_bom, args.newline):
                _write_stdout_bytes(piece)
            buf = getattr(sys.stdout, "buffer", None)
            if buf is not None:
                buf.flush()
    except UnicodeDecodeError as exc:
        print("错误：按探测编码 %s 解码失败：%s" % (detection["encoding"], exc), file=sys.stderr)
        return 1
    except OSError as exc:
        print("错误：写入失败：%s" % exc, file=sys.stderr)
        return 1

    if args.report or args.json:
        _emit_report(report, args, report_stream)
    return 0


if __name__ == "__main__":
    sys.exit(main())
