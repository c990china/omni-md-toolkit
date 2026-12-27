# -*- coding: utf-8 -*-
"""omni-md-toolkit 本地 HTTP API（纯标准库：http.server.ThreadingHTTPServer）。

把工具集的核心能力暴露成 JSON API，方便其它服务或脚本调用：

  POST /convert      {path} 或 {content, format?}  -> {markdown}
  POST /lint         {path|content}               -> {issues, ok}
  POST /fix_tables   {path|content}               -> {markdown}
  POST /reorganize   {path|content}               -> {markdown}
  GET  /health                                    -> {status}
  GET  /version                                   -> {name, version}

安全与边界：
  - 只允许读取 --root（默认当前目录）下的文件；`..` 与越界绝对路径返回 403
  - --token 可选：设置后要求 `Authorization: Bearer <token>`，否则 401
  - 请求体上限 --max-body（默认 2MB），超过返回 413
  - 错误统一 {error: {code, message}}；JSON 解析失败 400
  - 日志只写 stderr，stdout 不输出

用法：
  python scripts/serve_http.py --root . --host 127.0.0.1 --port 8000
  python scripts/serve_http.py --port 0            # 自动选端口，实际端口打印在 stderr
  python scripts/serve_http.py --token secret
"""
import argparse
import hmac
import html
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MAX_BODY = 2 * 1024 * 1024

try:
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _detect_version():
    try:
        from omni_md_toolkit import __version__
        return __version__
    except Exception:
        pass
    init = Path(HERE).parent / "src" / "omni_md_toolkit" / "__init__.py"
    try:
        m = re.search(r'__version__\s*=\s*"([^"]+)"', init.read_text(encoding="utf-8"))
        if m:
            return m.group(1)
    except Exception:
        pass
    return "unknown"


VERSION = _detect_version()

_MODULES = {}
_MODULES_LOCK = threading.Lock()


def _get_mod(name):
    with _MODULES_LOCK:
        mod = _MODULES.get(name)
        if mod is None:
            target = os.path.join(HERE, name + ".py")
            spec = importlib.util.spec_from_file_location("omdt_http_" + name, target)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _MODULES[name] = mod
        return mod


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# ---------------------------------------------------------------- HTML -> Markdown

class _HtmlToMd(HTMLParser):
    """极简 HTML -> Markdown（仅标准库），覆盖标题/段落/强调/代码/列表/链接/图片。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hrefs = []
        self.in_pre = False
        self.lists = []

    def _text(self):
        return "".join(self.parts)

    def _newline(self):
        s = self._text()
        if s and not s.endswith("\n"):
            self.parts.append("\n")

    def _blank(self):
        s = self._text()
        if not s:
            return
        if s.endswith("\n\n"):
            return
        if s.endswith("\n"):
            self.parts.append("\n")
        else:
            self.parts.append("\n\n")

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attr = {k.lower(): (v or "") for k, v in attrs}
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._blank()
            self.parts.append("#" * int(tag[1]) + " ")
        elif tag in ("p", "div", "section", "article"):
            self._blank()
        elif tag == "br":
            self.parts.append("\n")
        elif tag == "hr":
            self._blank()
            self.parts.append("---\n\n")
        elif tag in ("strong", "b"):
            if not self.in_pre:
                self.parts.append("**")
        elif tag in ("em", "i"):
            if not self.in_pre:
                self.parts.append("*")
        elif tag == "pre":
            self._blank()
            self.parts.append("```\n")
            self.in_pre = True
        elif tag == "code":
            if not self.in_pre:
                self.parts.append("`")
        elif tag in ("ul", "ol"):
            self._blank()
            self.lists.append([tag, 0])
        elif tag == "li":
            self._newline()
            if self.lists:
                kind = self.lists[-1][0]
                if kind == "ol":
                    self.lists[-1][1] += 1
                    self.parts.append("%d. " % self.lists[-1][1])
                else:
                    self.parts.append("- ")
        elif tag == "blockquote":
            self._blank()
            self.parts.append("> ")
        elif tag == "a":
            self.hrefs.append(attr.get("href", ""))
            self.parts.append("[")
        elif tag == "img":
            self.parts.append("![%s](%s)" % (attr.get("alt", ""), attr.get("src", "")))

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "div", "section", "article"):
            self._blank()
        elif tag in ("strong", "b"):
            if not self.in_pre:
                self.parts.append("**")
        elif tag in ("em", "i"):
            if not self.in_pre:
                self.parts.append("*")
        elif tag == "pre":
            self.in_pre = False
            self._newline()
            self.parts.append("```")
            self._blank()
        elif tag == "code":
            if not self.in_pre:
                self.parts.append("`")
        elif tag in ("ul", "ol"):
            if self.lists:
                self.lists.pop()
            self._blank()
        elif tag == "li":
            self._newline()
        elif tag == "blockquote":
            self._newline()
        elif tag == "a":
            href = self.hrefs.pop() if self.hrefs else ""
            self.parts.append("](%s)" % href)

    def handle_data(self, data):
        if self.in_pre:
            self.parts.append(data)
        else:
            self.parts.append(html.unescape(data))


def _html_to_markdown(text):
    parser = _HtmlToMd()
    parser.feed(text)
    parser.close()
    out = "".join(parser.parts)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    out = out.strip()
    return out + "\n" if out else ""


def _convert_content(content, fmt):
    key = fmt.strip().lower().lstrip(".")
    if key in ("", "md", "markdown", "txt", "text"):
        return content
    if key in ("html", "htm"):
        return _html_to_markdown(content)
    raise ApiError(400, "unsupported_format", "不支持的 content format：%s" % fmt)


# ---------------------------------------------------------------- 路径与输入

def resolve_path(root, raw):
    if not isinstance(raw, str) or not raw.strip():
        raise ApiError(400, "invalid_field", "path 必须是非空字符串")
    p = Path(raw)
    if ".." in p.parts:
        raise ApiError(403, "forbidden", "禁止路径穿越（..）")
    try:
        candidate = p.resolve() if p.is_absolute() else (root / p).resolve()
    except OSError:
        raise ApiError(400, "invalid_field", "无法解析路径")
    if not candidate.is_relative_to(root):
        raise ApiError(403, "forbidden", "路径越出允许的根目录")
    if not candidate.exists():
        raise ApiError(404, "not_found", "文件不存在：%s" % raw)
    if not candidate.is_file():
        raise ApiError(400, "invalid_field", "路径不是普通文件：%s" % raw)
    return candidate


def extract_source(payload):
    has_path = payload.get("path") is not None
    has_content = payload.get("content") is not None
    if has_path and has_content:
        raise ApiError(400, "bad_request", "path 与 content 只能二选一")
    if not has_path and not has_content:
        raise ApiError(400, "missing_field", "必须提供 path 或 content")
    if has_path:
        if not isinstance(payload["path"], str):
            raise ApiError(400, "invalid_field", "path 必须是字符串")
        return "path", payload["path"]
    if not isinstance(payload["content"], str):
        raise ApiError(400, "invalid_field", "content 必须是字符串")
    return "content", payload["content"]


def read_text_target(root, kind, value):
    if kind == "content":
        return value
    path = resolve_path(root, value)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ApiError(500, "read_failed", "读取失败：%s" % exc)
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ApiError(400, "invalid_encoding", "文件不是合法 UTF-8：%s" % exc)


def convert_file(root, raw_path):
    path = resolve_path(root, raw_path)
    conv = _get_mod("convert")
    try:
        with tempfile.TemporaryDirectory(prefix="omdt_http_") as tmp:
            out_path = os.path.join(tmp, "out.md")
            assets_dir = os.path.join(tmp, "assets")
            os.makedirs(assets_dir, exist_ok=True)
            md = conv.convert_text(str(path), out_path, assets_dir)
    except Exception as exc:
        raise ApiError(400, "conversion_failed", "转换失败：%s" % exc)
    return md if isinstance(md, str) else str(md)


# ---------------------------------------------------------------- 端点业务

def op_convert(server, payload):
    kind, value = extract_source(payload)
    if kind == "content":
        fmt = payload.get("format", "md")
        if fmt is None:
            fmt = "md"
        if not isinstance(fmt, str):
            raise ApiError(400, "invalid_field", "format 必须是字符串")
        return 200, {"markdown": _convert_content(value, fmt)}
    return 200, {"markdown": convert_file(server.root, value)}


def op_lint(server, payload):
    kind, value = extract_source(payload)
    ml = _get_mod("md_lint")
    opt = SimpleNamespace(source=None, source_ext=None, source_dir=None,
                          recursive=False, max_per_rule=3)
    if kind == "content":
        rep = ml.Report(str(server.root / "content.md"), None)
        raw = value.encode("utf-8")
        try:
            ml.scan_text(value, raw, rep, opt)
        except Exception as exc:
            raise ApiError(500, "lint_failed", "体检异常：%s" % exc)
    else:
        path = resolve_path(server.root, value)
        rep = ml.lint_file(str(path), opt)
    if rep.error:
        raise ApiError(400, "lint_failed", rep.error)
    issues = [
        {
            "rule": f["code"],
            "level": f["level"],
            "line": f["line"],
            "message": f["msg"] or f["snippet"],
        }
        for f in rep.findings
    ]
    ok = not any(i["level"] == "E" for i in issues)
    return 200, {"issues": issues, "ok": ok}


def op_fix_tables(server, payload):
    kind, value = extract_source(payload)
    text = read_text_target(server.root, kind, value)
    ft = _get_mod("fix_tables")
    log = []
    try:
        markdown = ft.process_text(text, log, collapse=True)
    except Exception as exc:
        raise ApiError(500, "fix_tables_failed", "表格修复异常：%s" % exc)
    return 200, {"markdown": markdown}


def op_reorganize(server, payload):
    kind, value = extract_source(payload)
    text = read_text_target(server.root, kind, value)
    mr = _get_mod("md_reorganizer")
    try:
        markdown = mr.full_reorganize(text)
    except Exception as exc:
        raise ApiError(500, "reorganize_failed", "自整理异常：%s" % exc)
    return 200, {"markdown": markdown}


# ---------------------------------------------------------------- HTTP Handler

class _Handler(BaseHTTPRequestHandler):
    server_version = "omni-md-toolkit/" + VERSION

    def log_message(self, fmt, *args):
        sys.stderr.write("[serve] %s - %s\n" % (self.address_string(), fmt % args))
        sys.stderr.flush()

    def _send_json(self, status, payload, extra_headers=None):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _send_error(self, status, code, message):
        if status in (401, 403, 413):
            self.close_connection = True
        headers = [("WWW-Authenticate", "Bearer")] if status == 401 else None
        self._send_json(status, {"error": {"code": code, "message": message}}, headers)

    def _check_auth(self):
        token = getattr(self.server, "token", None)
        if not token:
            return
        auth = self.headers.get("Authorization", "")
        parts = auth.split(None, 1)
        ok = (len(parts) == 2 and parts[0].lower() == "bearer"
              and hmac.compare_digest(parts[1].strip(), token))
        if not ok:
            raise ApiError(401, "unauthorized", "缺少或无效的 Bearer token")

    def _read_body(self):
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            length = 0
        else:
            try:
                length = int(raw_len)
            except ValueError:
                raise ApiError(400, "bad_request", "Content-Length 非法")
            if length < 0:
                raise ApiError(400, "bad_request", "Content-Length 非法")
        if length > self.server.max_body:
            raise ApiError(413, "payload_too_large",
                           "请求体超过上限 %d 字节" % self.server.max_body)
        data = self.rfile.read(length) if length else b""
        if len(data) != length:
            raise ApiError(400, "bad_request", "请求体不完整")
        return data

    def _read_json(self):
        data = self._read_body()
        try:
            obj = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, "invalid_json", "请求体不是合法 JSON：%s" % exc)
        if not isinstance(obj, dict):
            raise ApiError(400, "invalid_json", "请求体必须是 JSON 对象")
        return obj

    def _dispatch(self, method):
        try:
            self._check_auth()
            route = urlsplit(self.path).path
            if len(route) > 1:
                route = route.rstrip("/")
            if method == "GET":
                self._handle_get(route)
            else:
                self._handle_post(route)
        except ApiError as exc:
            self._send_error(exc.status, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001
            sys.stderr.write("[serve] 未处理异常：%s: %s\n" % (type(exc).__name__, exc))
            sys.stderr.flush()
            self._send_error(500, "internal_error", "服务器内部错误")

    def _handle_get(self, route):
        if route == "/health":
            self._send_json(200, {"status": "ok"})
        elif route == "/version":
            self._send_json(200, {"name": "omni-md-toolkit", "version": VERSION})
        else:
            raise ApiError(404, "not_found", "未知路径：%s" % route)

    def _handle_post(self, route):
        if route not in ("/convert", "/lint", "/fix_tables", "/reorganize"):
            raise ApiError(404, "not_found", "未知路径：%s" % route)
        payload = self._read_json()
        if route == "/convert":
            status, body = op_convert(self.server, payload)
        elif route == "/lint":
            status, body = op_lint(self.server, payload)
        elif route == "/fix_tables":
            status, body = op_fix_tables(self.server, payload)
        else:
            status, body = op_reorganize(self.server, payload)
        self._send_json(status, body)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_HEAD(self):
        self._dispatch("GET")

    def do_PUT(self):
        self._send_error(405, "method_not_allowed", "仅支持 GET / POST")

    def do_DELETE(self):
        self._send_error(405, "method_not_allowed", "仅支持 GET / POST")


class _ApiServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, handler_class, root, token, max_body):
        super().__init__(server_address, handler_class)
        self.root = root
        self.token = token
        self.max_body = max_body


def create_server(host="127.0.0.1", port=0, root=".", token=None, max_body=DEFAULT_MAX_BODY):
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise ValueError("--root 不是目录：%s" % root)
    if max_body <= 0:
        raise ValueError("--max-body 必须为正整数")
    return _ApiServer((host, port), _Handler, root_path, token, max_body)


def main(argv=None):
    ap = argparse.ArgumentParser(description="omni-md-toolkit 本地 HTTP API（JSON）")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    ap.add_argument("--port", type=int, default=0, help="监听端口（默认 0 自动选端口）")
    ap.add_argument("--root", default=".", help="允许读取的根目录（默认当前目录）")
    ap.add_argument("--token", default=None, help="可选 Bearer token；设置后所有请求都要带")
    ap.add_argument("--max-body", type=int, default=DEFAULT_MAX_BODY,
                    help="请求体上限字节数（默认 2MB）")
    a = ap.parse_args(argv)

    try:
        server = create_server(a.host, a.port, a.root, a.token, a.max_body)
    except (OSError, ValueError) as exc:
        sys.stderr.write("[serve] 启动失败：%s\n" % exc)
        sys.stderr.flush()
        return 1

    host, port = server.server_address[:2]
    sys.stderr.write("[serve] listening on http://%s:%s (root=%s)\n"
                     % (host, port, Path(a.root).resolve()))
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("[serve] 收到中断，正在关闭...\n")
        sys.stderr.flush()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
