# -*- coding: utf-8 -*-
"""EML 邮件 (.eml) -> Markdown。

- 解析邮件头（From / To / Cc / Date / Subject），用标准库 ``email`` 解码 RFC 2047 编码头
- 正文优先 text/plain；没有明文时把 text/html 转成 Markdown
- 附件列成清单（文件名 + 大小 + MIME 类型），默认不落盘；
  传入 ``--save-attachments DIR`` 时把附件写入该目录
- 不依赖任何重库；HTML 转换用已有的 beautifulsoup4

用法：

    python scripts/eml_to_md.py <in.eml> [-o out.md] [--save-attachments DIR]
"""
import argparse
import email
import email.policy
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


# ---------------------------------------------------------------- 头部解码

def decode_header_value(value):
    if value is None:
        return ""
    try:
        parts = []
        for chunk, charset in email.header.decode_header(str(value)):
            if isinstance(chunk, bytes):
                enc = charset or "utf-8"
                try:
                    parts.append(chunk.decode(enc, errors="replace"))
                except LookupError:
                    parts.append(chunk.decode("utf-8", errors="replace"))
            else:
                parts.append(chunk)
        return re.sub(r"\s+", " ", "".join(parts)).strip()
    except Exception:
        return str(value).strip()


# ---------------------------------------------------------------- HTML -> Markdown（精简）

def html_to_md(text):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    def inline(node):
        if isinstance(node, str):
            return re.sub(r"\s+", " ", node)
        name = node.name
        inner = "".join(inline(c) for c in node.children)
        if name in ("strong", "b"):
            s = inner.strip()
            return "**%s**" % s if s else ""
        if name in ("em", "i"):
            s = inner.strip()
            return "*%s*" % s if s else ""
        if name == "code":
            s = inner.strip()
            return "`%s`" % s if s else ""
        if name == "a":
            s = inner.strip()
            href = node.get("href", "")
            return "[%s](%s)" % (s or href, href) if href else s
        if name == "br":
            return "\n"
        if name in ("p", "div", "tr", "li"):
            return inner + "\n"
        return inner

    blocks = []

    def walk(node):
        if isinstance(node, str):
            return
        name = node.name
        if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            txt = inline(node).strip()
            if txt:
                blocks.append("#" * int(name[1]) + " " + txt)
            return
        if name == "p":
            txt = inline(node).strip()
            if txt:
                blocks.append(txt)
            return
        if name == "pre":
            txt = node.get_text().strip("\n")
            if txt:
                blocks.append("```\n%s\n```" % txt)
            return
        if name in ("ul", "ol"):
            items = []
            for i, li in enumerate(node.find_all("li", recursive=False), 1):
                txt = inline(li).strip().replace("\n", " ")
                if not txt:
                    continue
                if name == "ol":
                    items.append("%d. %s" % (i, txt))
                else:
                    items.append("- %s" % txt)
            if items:
                blocks.append("\n".join(items))
            return
        if name == "table":
            rows = []
            for tr in node.find_all("tr"):
                cells = [inline(c).strip().replace("\n", " ") for c in tr.find_all(["th", "td"])]
                if any(cells):
                    rows.append(cells)
            if rows:
                width = max(len(r) for r in rows)
                rows = [r + [""] * (width - len(r)) for r in rows]
                lines = ["| " + " | ".join(r) + " |" for r in rows]
                lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
                blocks.append("\n".join(lines))
            return
        if name == "blockquote":
            txt = inline(node).strip()
            if txt:
                blocks.append("\n".join("> " + ln for ln in txt.splitlines()))
            return
        for child in node.children:
            walk(child)

    body = soup.body or soup
    walk(body)
    out = "\n\n".join(b for b in blocks if b.strip())
    out = html.unescape(out)
    return out.strip()


# ---------------------------------------------------------------- 正文与附件

def get_body_text(msg):
    plain = []
    htmls = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        disp = (part.get_content_disposition() or "").lower()
        if disp == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain":
            try:
                plain.append(part.get_content())
            except Exception:
                payload = part.get_payload(decode=True) or b""
                plain.append(payload.decode("utf-8", errors="replace"))
        elif ctype == "text/html":
            try:
                htmls.append(part.get_content())
            except Exception:
                payload = part.get_payload(decode=True) or b""
                htmls.append(payload.decode("utf-8", errors="replace"))
    if plain:
        text = "\n\n".join(p.strip() for p in plain if p.strip())
        if text:
            return text
    if htmls:
        return html_to_md("\n".join(htmls))
    return ""


def list_attachments(msg, save_dir=None):
    items = []
    if save_dir:
        os.makedirs(save_dir, exist_ok=True)
    for part in msg.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        disp = (part.get_content_disposition() or "").lower()
        if not filename and disp != "attachment":
            continue
        if filename:
            filename = decode_header_value(filename)
        if not filename:
            filename = "attachment.bin"
        filename = os.path.basename(filename.replace("\\", "/")) or "attachment.bin"
        data = part.get_payload(decode=True) or b""
        ctype = part.get_content_type()
        items.append((filename, len(data), ctype, data))
    lines = []
    for i, (filename, size, ctype, data) in enumerate(items, 1):
        lines.append("- `%s`（%s，%s）" % (filename, human_size(size), ctype))
        if save_dir:
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename) or "attachment.bin"
            path = os.path.join(save_dir, safe)
            stem, ext = os.path.splitext(path)
            n = 1
            while os.path.exists(path):
                path = "%s_%d%s" % (stem, n, ext)
                n += 1
            with open(path, "wb") as f:
                f.write(data)
    return lines


def human_size(n):
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f KB" % (n / 1024.0)
    return "%.1f MB" % (n / (1024.0 * 1024.0))


def convert(path, save_attachments=None):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        msg = email.message_from_bytes(raw, policy=email.policy.compat32)
    except Exception as e:
        raise ValueError("无法解析邮件：%s" % e)

    subject = decode_header_value(msg.get("Subject")) or "（无主题）"
    from_ = decode_header_value(msg.get("From"))
    to = decode_header_value(msg.get("To"))
    cc = decode_header_value(msg.get("Cc"))
    date = decode_header_value(msg.get("Date"))

    lines = ["# %s" % subject, ""]
    meta = [
        ("发件人", from_),
        ("收件人", to),
        ("抄送", cc),
        ("日期", date),
    ]
    for k, v in meta:
        if v:
            lines.append("- **%s**：%s" % (k, v))
    lines.append("")

    body = get_body_text(msg)
    if body:
        lines.append(body)
        lines.append("")

    attach_lines = list_attachments(msg, save_attachments)
    if attach_lines:
        lines.append("## 附件")
        lines.append("")
        lines.extend(attach_lines)
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="eml_to_md",
        description="EML 邮件 (.eml) -> Markdown：邮件头 + 正文（纯文本优先，否则 HTML 转 MD）+ 附件清单")
    ap.add_argument("input", help="输入 .eml 文件")
    ap.add_argument("-o", "--output", default=None, help="输出 .md（默认同名同目录）")
    ap.add_argument("--save-attachments", metavar="DIR", default=None,
                    help="把附件落盘到该目录（默认只列清单，不写二进制）")
    args = ap.parse_args(argv)

    src = args.input
    if not os.path.isfile(src):
        return die("文件不存在：%s" % src)
    out = args.output or os.path.splitext(src)[0] + ".md"

    try:
        md = convert(src, args.save_attachments)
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
