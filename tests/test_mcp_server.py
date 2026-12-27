"""MCP stdio 服务：握手、工具清单、五个工具调用与错误处理。"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import make_docx

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOL_NAMES = {"convert", "lint", "reorganize", "fix_tables", "ad_clean"}


class McpClient:
    def __init__(self):
        env = dict(os.environ)
        src = str(REPO_ROOT / "src")
        env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
        env["PYTHONUTF8"] = "1"
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "omni_md_toolkit", "mcp"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=str(REPO_ROOT), env=env, text=True, encoding="utf-8", errors="replace",
        )

    def send_raw(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def send(self, obj):
        self.send_raw(json.dumps(obj, ensure_ascii=False))

    def read(self):
        line = self.proc.stdout.readline()
        if not line:
            raise AssertionError("MCP 服务未返回任何内容（进程可能已退出）")
        return json.loads(line)

    def request(self, method, params=None, req_id=1):
        msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        return self.read()

    def call(self, name, arguments, req_id=2):
        return self.request("tools/call", {"name": name, "arguments": arguments}, req_id)

    def close(self):
        if not self.proc.stdin.closed:
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
        for stream in (self.proc.stdout, self.proc.stderr):
            if stream and not stream.closed:
                stream.close()


@pytest.fixture
def client():
    c = McpClient()
    yield c
    c.close()


def run_mcp_cli(*args):
    env = dict(os.environ)
    src = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "omni_md_toolkit", "mcp", *args],
        capture_output=True, env=env, cwd=str(REPO_ROOT), check=False,
        text=True, encoding="utf-8", errors="replace",
    )


# ---------------------------------------------------------------- 握手与基础协议

def test_initialize_handshake_and_initialized_notification_is_silent(client):
    r = client.request("initialize", {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "test-client", "version": "1.0"},
    }, req_id=1)
    assert r["jsonrpc"] == "2.0" and r["id"] == 1
    result = r["result"]
    assert result["protocolVersion"] == "2024-11-05"
    assert "tools" in result["capabilities"]
    assert result["serverInfo"]["name"] == "omni-md-toolkit"
    assert result["serverInfo"]["version"]

    # notifications/initialized 必须不回包：紧接着的 ping 应是下一帧
    client.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    client.send({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    r2 = client.read()
    assert r2["id"] == 2 and r2["result"] == {}


def test_tools_list_has_five_well_formed_tools(client):
    r = client.request("tools/list", {}, req_id=1)
    tools = r["result"]["tools"]
    assert len(tools) == 5
    assert {t["name"] for t in tools} == TOOL_NAMES
    for tool in tools:
        assert isinstance(tool["name"], str) and tool["name"]
        assert isinstance(tool["description"], str) and tool["description"]
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert "path" in schema["required"]
        assert "path" in schema["properties"]
        assert schema["properties"]["path"]["type"] == "string"


# ---------------------------------------------------------------- 五个工具调用

def test_tools_call_convert(client, tmp_path):
    docx = make_docx(tmp_path / "报告.docx")
    r = client.call("convert", {"path": str(docx)})
    assert "error" not in r
    result = r["result"]
    assert not result.get("isError", False)
    assert result["content"][0]["type"] == "text"
    assert "季度工作报告" in result["content"][0]["text"]


def test_tools_call_lint(client, tmp_path):
    md = tmp_path / "bad.md"
    md.write_text("# 标题\n\n#### 跳级标题\n\n正文。\n", encoding="utf-8")
    r = client.call("lint", {"path": str(md)})
    result = r["result"]
    assert not result.get("isError", False)
    payload = json.loads(result["content"][0]["text"])
    assert payload["file"] == str(md)
    assert isinstance(payload["findings"], list) and payload["findings"]
    assert set(payload["summary"]) == {"E", "W", "I"}
    assert all("code" in f and "level" in f for f in payload["findings"])


def test_tools_call_reorganize(client, tmp_path):
    md = tmp_path / "raw.md"
    md.write_text("# 标题\n正文一行。\n## 结论\n结果。\n", encoding="utf-8")
    r = client.call("reorganize", {"path": str(md)})
    result = r["result"]
    assert not result.get("isError", False)
    text = result["content"][0]["text"]
    assert "# 标题" in text and "正文一行。" in text
    assert "\n\n## 结论" in text                      # 标题前补了空行
    assert md.read_text(encoding="utf-8").count("\n## 结论") == 1   # 不写回源文件


def test_tools_call_fix_tables(client, tmp_path):
    md = tmp_path / "table.md"
    md.write_text("| A | B |\n| 1 | 2 | 3 |\n", encoding="utf-8")
    r = client.call("fix_tables", {"path": str(md)})
    result = r["result"]
    assert not result.get("isError", False)
    text = result["content"][0]["text"]
    assert "| --- | --- | --- |" in text
    assert "| 1 | 2 | 3 |" in text
    assert md.read_text(encoding="utf-8") == "| A | B |\n| 1 | 2 | 3 |\n"


def test_tools_call_ad_clean(client, tmp_path):
    md = tmp_path / "ad.md"
    md.write_text("正文第一段。\n立即购买课程\n结尾。\n", encoding="utf-8")
    r = client.call("ad_clean", {"path": str(md)})
    result = r["result"]
    assert not result.get("isError", False)
    text = result["content"][0]["text"]
    assert "立即购买" not in text
    assert "正文第一段。" in text and "结尾。" in text


def test_tools_call_ad_clean_custom_keywords(client, tmp_path):
    md = tmp_path / "ad.md"
    md.write_text("正文。\n加我领红包\n结尾。\n", encoding="utf-8")
    r = client.call("ad_clean", {"path": str(md), "keywords": "领红包"})
    text = r["result"]["content"][0]["text"]
    assert "领红包" not in text and "正文。" in text


# ---------------------------------------------------------------- 错误处理

def test_unknown_method_returns_32601(client):
    r = client.request("no/such/method", {}, req_id=7)
    assert r["id"] == 7
    assert r["error"]["code"] == -32601


def test_unknown_tool_returns_32602(client, tmp_path):
    r = client.call("no_such_tool", {"path": str(tmp_path / "a.md")}, req_id=8)
    assert r["error"]["code"] == -32602


def test_missing_required_param_returns_32602(client):
    r = client.call("lint", {}, req_id=9)
    assert r["error"]["code"] == -32602
    assert "path" in r["error"]["message"]


def test_missing_file_returns_readable_is_error_result(client, tmp_path):
    r = client.call("lint", {"path": str(tmp_path / "nope.md")})
    result = r["result"]
    assert result["isError"] is True
    assert "nope.md" in result["content"][0]["text"]


def test_invalid_json_line_returns_32700_and_server_keeps_running(client):
    client.send_raw("{not a json line")
    r = client.read()
    assert r["jsonrpc"] == "2.0" and r["id"] is None
    assert r["error"]["code"] == -32700
    r2 = client.request("ping", req_id=10)
    assert r2["id"] == 10 and r2["result"] == {}


# ---------------------------------------------------------------- CLI 元信息

def test_help_lists_all_tools():
    r = run_mcp_cli("--help")
    assert r.returncode == 0
    for name in TOOL_NAMES:
        assert name in r.stdout, name


def test_version_flag():
    r = run_mcp_cli("--version")
    assert r.returncode == 0
    assert "omni-md-toolkit-mcp" in r.stdout
