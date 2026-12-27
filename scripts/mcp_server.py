# -*- coding: utf-8 -*-
"""omni-md-toolkit 的 MCP（Model Context Protocol）stdio 服务。

传输：stdio，逐行 NDJSON 的 JSON-RPC 2.0（每行一条完整 JSON，不依赖第三方库）。
日志一律写 stderr，stdout 只输出协议帧。

方法：initialize / notifications/initialized（忽略）/ tools/list / tools/call / ping。
工具：convert / lint / reorganize / fix_tables / ad_clean（复用 scripts/ 下既有脚本）。
"""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

for _stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass

SERVER_NAME = "omni-md-toolkit"
PROTOCOL_VERSION = "2024-11-05"

_MODULES = {}


def _version():
    try:
        import omni_md_toolkit
        ver = getattr(omni_md_toolkit, "__version__", None)
        if ver:
            return str(ver)
    except Exception:
        pass
    try:
        root = os.path.dirname(HERE)
        with io.open(os.path.join(root, "pyproject.toml"), encoding="utf-8") as f:
            m = re.search(r'^version\s*=\s*"([^"]+)"', f.read(), re.M)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "0.0.0"


def _load_script(name):
    """按文件路径加载 scripts/<name>.py（与 scripts 彼此加载的方式一致）。"""
    mod = _MODULES.get(name)
    if mod is not None:
        return mod
    path = os.path.join(HERE, name + ".py")
    spec = importlib.util.spec_from_file_location("omdt_mcp_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _MODULES[name] = mod
    return mod


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class ToolError(Exception):
    """工具执行期的可读错误（以 isError 结果返回，不抛栈）。"""


TOOLS = [
    {
        "name": "convert",
        "description": "把任意受支持的文档转换成整理后的 Markdown 文本（不写回源目录）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "源文件路径（docx/pptx/pdf/xlsx/html/txt/md/epub 等）"},
                "pdf_engine": {
                    "type": "string",
                    "enum": ["extract_text", "markitdown"],
                    "default": "extract_text",
                    "description": "文本型 PDF 的抽取引擎",
                },
                "clean": {"type": "boolean", "default": True, "description": "是否执行版式自整理与文字广告清理"},
                "keep_decor": {"type": "boolean", "default": False, "description": "电子书是否保留章首装饰小图"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "lint",
        "description": "对 Markdown 文件做只读体检，返回 JSON 格式的问题列表与统计。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "待体检的 .md 文件路径"},
                "source": {"type": "string", "description": "可选：源文件路径，用于字符级无损比对"},
                "max_per_rule": {"type": "integer", "minimum": 1, "default": 3, "description": "每条规则最多保留的问题条数"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "reorganize",
        "description": "对 Markdown 文件执行版式自整理（断行、标题层级、空行规范化，幂等）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "输入 Markdown 文件路径"},
                "dedup": {"type": "boolean", "default": True, "description": "是否开启章节去重"},
                "proj_md": {"type": "boolean", "default": False, "description": "是否套用项目 Markdown 规范"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "fix_tables",
        "description": "修复 Markdown 中损坏或列数不齐的 GFM 表格，返回修复后的 Markdown 文本。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "输入 Markdown 文件路径"},
                "collapse": {"type": "boolean", "default": True, "description": "是否折叠相邻重复单元格"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "ad_clean",
        "description": "清理 Markdown 中的文字型广告行，返回清理后的 Markdown 文本。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "输入 Markdown 文件路径"},
                "keywords": {"type": "string", "description": "可选：自定义广告关键词，英文逗号分隔"},
            },
            "required": ["path"],
        },
    },
]


def _require_path(args):
    path = args.get("path")
    if not isinstance(path, str) or not path.strip():
        raise RpcError(-32602, "缺少必需参数 path（字符串）")
    if not os.path.isfile(path):
        raise ToolError("文件不存在或不是普通文件：%s" % path)
    return path


def _opt_bool(args, name, default):
    value = args.get(name, default)
    if not isinstance(value, bool):
        raise RpcError(-32602, "参数 %s 必须是布尔值" % name)
    return value


def _read_text(path):
    try:
        with io.open(path, encoding="utf-8-sig") as f:
            return f.read()
    except Exception as e:
        raise ToolError("读取失败：%s（%s）" % (path, e))


def _tool_convert(args):
    path = _require_path(args)
    pdf_engine = args.get("pdf_engine", "extract_text")
    if pdf_engine not in ("extract_text", "markitdown"):
        raise RpcError(-32602, "参数 pdf_engine 只能是 extract_text 或 markitdown")
    clean = _opt_bool(args, "clean", True)
    keep_decor = _opt_bool(args, "keep_decor", False)
    mod = _load_script("convert")
    err = io.StringIO()
    with tempfile.TemporaryDirectory(prefix="omdt_mcp_") as tmp:
        stem = os.path.splitext(os.path.basename(path))[0] or "out"
        out_path = os.path.join(tmp, stem + ".md")
        assets_dir = os.path.join(tmp, "assets_" + stem)
        with contextlib.redirect_stderr(err):
            rc = mod.run(path, out=out_path, assets_dir=assets_dir, do_clean=clean,
                         do_gate=False, pdf_engine=pdf_engine, keep_decor=keep_decor)
        if rc != 0:
            detail = err.getvalue().strip() or ("convert 返回退出码 %d" % rc)
            raise ToolError(detail)
        if not os.path.isfile(out_path):
            raise ToolError("convert 未产出 Markdown 文件：%s" % path)
        return _read_text(out_path)


def _tool_lint(args):
    path = _require_path(args)
    source = args.get("source")
    if source is not None:
        if not isinstance(source, str) or not source.strip():
            raise RpcError(-32602, "参数 source 必须是非空字符串")
        if not os.path.isfile(source):
            raise ToolError("源文件不存在：%s" % source)
    max_per_rule = args.get("max_per_rule", 3)
    if isinstance(max_per_rule, bool) or not isinstance(max_per_rule, int) or max_per_rule < 1:
        raise RpcError(-32602, "参数 max_per_rule 必须是正整数")
    mod = _load_script("md_lint")
    opt = argparse.Namespace(
        source=source, source_ext=None, source_dir=None,
        recursive=False, max_per_rule=max_per_rule, ignore="",
    )
    rep = mod.lint_file(path, opt)
    payload = {
        "file": rep.path,
        "source": rep.source if rep.source and os.path.exists(rep.source) else None,
        "error": rep.error,
        "stats": rep.stats,
        "findings": rep.findings,
        "summary": {"E": rep.count("E"), "W": rep.count("W"), "I": rep.count("I")},
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def _tool_reorganize(args):
    path = _require_path(args)
    dedup = _opt_bool(args, "dedup", True)
    proj_md = _opt_bool(args, "proj_md", False)
    text = _read_text(path)
    mod = _load_script("md_reorganizer")
    out = mod.full_reorganize(text, dedup=dedup)
    if proj_md:
        out = mod.format_project_md(out)
    return out


def _tool_fix_tables(args):
    path = _require_path(args)
    collapse = _opt_bool(args, "collapse", True)
    text = _read_text(path)
    mod = _load_script("fix_tables")
    log = []
    return mod.process_text(text, log, collapse=collapse)


def _tool_ad_clean(args):
    path = _require_path(args)
    keywords = args.get("keywords")
    kws = None
    if keywords is not None:
        if not isinstance(keywords, str):
            raise RpcError(-32602, "参数 keywords 必须是字符串")
        kws = [k.strip() for k in keywords.split(",") if k.strip()] or None
    text = _read_text(path)
    mod = _load_script("ad_clean")
    with contextlib.redirect_stderr(io.StringIO()):
        cleaned, _removed = mod.clean_text(text, kws)
    return cleaned


TOOL_HANDLERS = {
    "convert": _tool_convert,
    "lint": _tool_lint,
    "reorganize": _tool_reorganize,
    "fix_tables": _tool_fix_tables,
    "ad_clean": _tool_ad_clean,
}


def _handle_tools_call(msg):
    params = msg.get("params")
    if not isinstance(params, dict):
        raise RpcError(-32602, "tools/call 需要 params 对象")
    name = params.get("name")
    if not isinstance(name, str) or not name:
        raise RpcError(-32602, "缺少工具名 name")
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        raise RpcError(-32602, "未知工具：%s" % name)
    arguments = params.get("arguments")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise RpcError(-32602, "arguments 必须是对象")
    try:
        text = handler(arguments)
    except ToolError as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    return {"content": [{"type": "text", "text": text}]}


def _dispatch(msg):
    method = msg.get("method")
    if not isinstance(method, str) or not method:
        raise RpcError(-32600, "Invalid Request: 缺少 method")
    if method == "initialize":
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": _version()},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        return _handle_tools_call(msg)
    raise RpcError(-32601, "Method not found: %s" % method)


def _error_response(msg_id, code, message):
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def process_line(line):
    """处理一行 JSON-RPC 文本，返回响应 dict；通知返回 None。"""
    try:
        msg = json.loads(line)
    except Exception as e:
        return _error_response(None, -32700, "Parse error: %s" % e)
    if not isinstance(msg, dict):
        return _error_response(None, -32600, "Invalid Request")
    if "id" not in msg:
        return None
    msg_id = msg.get("id")
    try:
        result = _dispatch(msg)
    except RpcError as e:
        return _error_response(msg_id, e.code, e.message)
    except Exception as e:
        sys.stderr.write("[mcp] 内部错误：%s: %s\n" % (type(e).__name__, e))
        return _error_response(msg_id, -32603, "Internal error: %s" % e)
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def serve():
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        resp = process_line(line)
        if resp is None:
            continue
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def _build_parser():
    tool_lines = "\n".join("  %-12s %s" % (t["name"], t["description"]) for t in TOOLS)
    return argparse.ArgumentParser(
        prog="omni-md-toolkit mcp",
        description="omni-md-toolkit 的 MCP stdio 服务（逐行 NDJSON 的 JSON-RPC 2.0）。",
        epilog="暴露的工具：\n" + tool_lines
               + "\n\n传输：stdio；stdout 只输出协议帧，日志写 stderr。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )


def main(argv=None):
    ap = _build_parser()
    ap.add_argument("--version", action="version",
                    version="omni-md-toolkit-mcp " + _version())
    ap.parse_args(sys.argv[1:] if argv is None else argv)
    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
