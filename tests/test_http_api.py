"""本地 HTTP API（serve_http）：端点、鉴权、根目录边界、请求体上限、并发与入口日志。"""
import contextlib
import json
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import load_script


@contextlib.contextmanager
def running_server(mod, root, **kwargs):
    srv = mod.create_server("127.0.0.1", 0, str(root), **kwargs)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        yield base
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=5)


@pytest.fixture
def api(tmp_path):
    mod = load_script("serve_http")
    with running_server(mod, tmp_path) as base:
        yield mod, base, tmp_path


def request(base, path, method="GET", payload=None, raw=None, token=None):
    data = raw
    if data is None and payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    if token is not None:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_health_and_version(api):
    _mod, base, _root = api
    status, body = request(base, "/health")
    assert status == 200 and body == {"status": "ok"}

    status, body = request(base, "/version")
    assert status == 200
    assert body["name"] == "omni-md-toolkit"
    assert body["version"]


def test_convert_content_formats(api):
    _mod, base, _root = api
    status, body = request(base, "/convert", "POST",
                           {"content": "# 标题\n\n正文。\n"})
    assert status == 200 and body["markdown"] == "# 标题\n\n正文。\n"

    status, body = request(base, "/convert", "POST", {
        "content": "<h1>标题</h1><p>正文 <strong>加粗</strong>。</p><ul><li>一</li><li>二</li></ul>",
        "format": "html",
    })
    assert status == 200
    md = body["markdown"]
    assert "# 标题" in md
    assert "**加粗**" in md
    assert "- 一" in md and "- 二" in md


def test_convert_path_inside_root(api):
    _mod, base, root = api
    doc = root / "doc.md"
    doc.write_text("# 标题\n\n正文。\n", encoding="utf-8")

    status, body = request(base, "/convert", "POST", {"path": "doc.md"})
    assert status == 200
    assert "# 标题" in body["markdown"] and "正文" in body["markdown"]

    status, body = request(base, "/convert", "POST", {"path": str(doc)})
    assert status == 200
    assert "# 标题" in body["markdown"]


def test_convert_missing_fields_and_bad_json(api):
    _mod, base, _root = api
    status, body = request(base, "/convert", "POST", {})
    assert status == 400
    assert body["error"]["code"] == "missing_field"

    status, body = request(base, "/convert", "POST",
                           {"path": "a.md", "content": "# A\n"})
    assert status == 400
    assert body["error"]["code"] == "bad_request"

    status, body = request(base, "/convert", "POST",
                           {"content": "<p>x</p>", "format": "xml"})
    assert status == 400
    assert body["error"]["code"] == "unsupported_format"

    status, body = request(base, "/convert", "POST",
                           {"content": 123})
    assert status == 400
    assert body["error"]["code"] == "invalid_field"

    status, body = request(base, "/convert", "POST", raw=b"{not json")
    assert status == 400
    assert body["error"]["code"] == "invalid_json"
    assert set(body["error"]) >= {"code", "message"}


def test_lint_content_and_path(api):
    _mod, base, root = api
    status, body = request(base, "/lint", "POST",
                           {"content": "# 标题\n\n正文。\n"})
    assert status == 200
    assert body["ok"] is True
    assert isinstance(body["issues"], list)

    status, body = request(base, "/lint", "POST", {"content": "正文\n"})
    assert status == 200
    assert body["ok"] is False
    assert any(i["rule"] == "E-STR-01" for i in body["issues"])
    for issue in body["issues"]:
        assert set(issue) == {"rule", "level", "line", "message"}
        assert issue["level"] in {"E", "W", "I"}

    bad = root / "bad.md"
    bad.write_text("正文\n", encoding="utf-8")
    status, body = request(base, "/lint", "POST", {"path": "bad.md"})
    assert status == 200
    assert body["ok"] is False
    assert any(i["rule"] == "E-STR-01" for i in body["issues"])


def test_fix_tables_content_and_path(api):
    _mod, base, root = api
    broken = "| 姓名 | 姓名 | 备注 |\n| 张三 | 张三 | 无 |\n"
    status, body = request(base, "/fix_tables", "POST", {"content": broken})
    assert status == 200
    assert "| --- |" in body["markdown"]
    assert body["markdown"].count("张三") == 1

    table = root / "table.md"
    table.write_text(broken, encoding="utf-8")
    status, body = request(base, "/fix_tables", "POST", {"path": "table.md"})
    assert status == 200
    assert "| --- |" in body["markdown"]
    # API 只返回结果，不改写磁盘文件
    assert table.read_text(encoding="utf-8") == broken


def test_reorganize_content_and_path(api):
    _mod, base, root = api
    messy = "\n\n# 标题\n\n\n\n\n正文第一段，测试.\n"
    status, body = request(base, "/reorganize", "POST", {"content": messy})
    assert status == 200
    md = body["markdown"]
    assert md.startswith("# 标题")
    assert "\n\n\n" not in md

    src = root / "messy.md"
    src.write_text(messy, encoding="utf-8")
    status, body = request(base, "/reorganize", "POST", {"path": "messy.md"})
    assert status == 200
    assert body["markdown"].startswith("# 标题")


def test_path_traversal_and_outside_paths_forbidden(tmp_path):
    mod = load_script("serve_http")
    root = tmp_path / "root"
    root.mkdir()
    secret = tmp_path / "secret.md"
    secret.write_text("# 秘密\n", encoding="utf-8")
    with running_server(mod, root) as base:
        for bad_path in ("../secret.md", str(secret), "sub/../../secret.md"):
            status, body = request(base, "/convert", "POST", {"path": bad_path})
            assert status == 403, bad_path
            assert body["error"]["code"] == "forbidden"

        status, body = request(base, "/convert", "POST", {"path": "missing.md"})
        assert status == 404
        assert body["error"]["code"] == "not_found"


def test_token_authentication(tmp_path):
    mod = load_script("serve_http")
    with running_server(mod, tmp_path, token="s3cret") as base:
        status, body = request(base, "/health")
        assert status == 401
        assert body["error"]["code"] == "unauthorized"

        status, body = request(base, "/health", token="wrong")
        assert status == 401

        status, body = request(base, "/health", token="s3cret")
        assert status == 200 and body == {"status": "ok"}

        status, body = request(base, "/lint", "POST",
                               {"content": "# 标题\n\n正文。\n"}, token="s3cret")
        assert status == 200 and body["ok"] is True


def test_max_body_limit_returns_413(tmp_path):
    mod = load_script("serve_http")
    with running_server(mod, tmp_path, max_body=100) as base:
        status, body = request(base, "/fix_tables", "POST",
                               {"content": "| A | B |\n" * 30})
        assert status == 413
        assert body["error"]["code"] == "payload_too_large"

        # 服务在拒绝超大请求后仍可用
        status, body = request(base, "/health")
        assert status == 200 and body == {"status": "ok"}


def test_concurrent_requests(api):
    _mod, base, _root = api

    def call(marker):
        content = "| 列 | 列 |\n| %s | %s |\n" % (marker, marker)
        return request(base, "/fix_tables", "POST", {"content": content})

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(call, "甲"), pool.submit(call, "乙")]
        results = [f.result(timeout=10) for f in futures]
    for (status, body), marker in zip(results, ("甲", "乙")):
        assert status == 200
        assert marker in body["markdown"]
        assert "| --- |" in body["markdown"]


def test_unknown_route_and_method(api):
    _mod, base, _root = api
    status, body = request(base, "/nope")
    assert status == 404
    assert body["error"]["code"] == "not_found"

    status, body = request(base, "/nope", "POST", {})
    assert status == 404

    status, body = request(base, "/health", "PUT", raw=b"")
    assert status == 405
    assert body["error"]["code"] == "method_not_allowed"


def test_main_logs_port_to_stderr_and_stdout_silent(tmp_path, monkeypatch, capsys):
    mod = load_script("serve_http")
    state = {}

    class FakeServer:
        server_address = ("127.0.0.1", 43210)

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            state["closed"] = True

    def fake_create(host, port, root, token, max_body):
        state["args"] = (host, port, str(root), token, max_body)
        return FakeServer()

    monkeypatch.setattr(mod, "create_server", fake_create)
    rc = mod.main(["--port", "0", "--root", str(tmp_path)])
    out, err = capsys.readouterr()
    assert rc == 0
    assert out == ""
    assert "43210" in err
    assert state["closed"] is True
    assert state["args"][0] == "127.0.0.1"
    assert state["args"][1] == 0


def test_html_double_decode_not_injected():
    """回归 #32：&amp;lt; 只应解码一次为 &lt;，不得变成 < 注入到 Markdown。"""
    mod = load_script("serve_http")
    out = mod._html_to_markdown("<p>&amp;lt;script&amp;gt;</p>")
    assert "&lt;script&gt;" in out
    assert "<script>" not in out
