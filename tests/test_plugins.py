"""插件机制：entry point 发现、列出、调用，以及重名/导入失败的错误处理。"""
import importlib.util
import json

from conftest import REPO_ROOT, load_script

from omni_md_toolkit import cli, plugins


class FakeDist:
    def __init__(self, name):
        self.name = name


class FakeEntryPoint:
    def __init__(self, name, value, fn=None, load_error=None, dist="demo-plugin"):
        self.name = name
        self.value = value
        self._fn = fn
        self._load_error = load_error
        self.dist = FakeDist(dist) if dist is not None else None

    def load(self):
        if self._load_error is not None:
            raise self._load_error
        return self._fn


def patch_entry_points(monkeypatch, eps):
    calls = []

    def fake_entry_points(*, group=None):
        calls.append(group)
        return eps

    monkeypatch.setattr(plugins.importlib.metadata, "entry_points", fake_entry_points)
    return calls


def test_list_plugins_discovers_and_sorts(monkeypatch):
    def zeta(argv):
        return 0

    def alpha(argv):
        return 0

    eps = [
        FakeEntryPoint("zeta", "zmod:main", zeta, dist="zdist"),
        FakeEntryPoint("alpha", "amod:main", alpha, dist="adist"),
    ]
    calls = patch_entry_points(monkeypatch, eps)

    result = plugins.list_plugins()

    assert calls == [plugins.ENTRY_POINT_GROUP]
    assert [r["name"] for r in result] == ["alpha", "zeta"]
    assert result[0] == {
        "name": "alpha", "module": "amod:main", "dist": "adist", "error": None,
    }
    assert result[1]["dist"] == "zdist"


def test_list_plugins_reports_duplicate_name_without_crashing(monkeypatch):
    eps = [
        FakeEntryPoint("dup", "mod_a:main", lambda argv: 0, dist="a"),
        FakeEntryPoint("dup", "mod_b:main", lambda argv: 0, dist="b"),
    ]
    patch_entry_points(monkeypatch, eps)

    result = plugins.list_plugins()

    assert len(result) == 2
    ok = [r for r in result if r["error"] is None]
    bad = [r for r in result if r["error"] is not None]
    assert len(ok) == 1 and ok[0]["module"] == "mod_a:main"
    assert len(bad) == 1 and "重复" in bad[0]["error"]
    assert bad[0]["module"] == "mod_b:main"


def test_list_plugins_reports_import_error_and_non_callable(monkeypatch):
    eps = [
        FakeEntryPoint("broken", "broken_mod:main", load_error=ImportError("no such module")),
        FakeEntryPoint("notfn", "plain_mod:VALUE", fn=42),
        FakeEntryPoint("good", "good_mod:main", fn=lambda argv: 0),
    ]
    patch_entry_points(monkeypatch, eps)

    result = plugins.list_plugins()
    by_name = {r["name"]: r for r in result}

    assert "no such module" in by_name["broken"]["error"]
    assert "ImportError" in by_name["broken"]["error"]
    assert "不可调用" in by_name["notfn"]["error"]
    assert by_name["good"]["error"] is None


def test_list_plugins_survives_discovery_failure(monkeypatch):
    def boom(*, group=None):
        raise RuntimeError("metadata broken")

    monkeypatch.setattr(plugins.importlib.metadata, "entry_points", boom)
    result = plugins.list_plugins()
    assert len(result) == 1
    assert "metadata broken" in result[0]["error"]


def test_load_plugin_returns_callable(monkeypatch):
    seen = []

    def main(argv):
        seen.append(argv)
        return 7

    patch_entry_points(monkeypatch, [FakeEntryPoint("echo", "echo_mod:main", main)])
    fn = plugins.load_plugin("echo")
    assert callable(fn)
    assert fn(["--flag", "x"]) == 7
    assert seen == [["--flag", "x"]]


def test_load_plugin_errors_are_value_errors(monkeypatch):
    eps = [
        FakeEntryPoint("dup", "a:main", lambda argv: 0),
        FakeEntryPoint("dup", "b:main", lambda argv: 0),
        FakeEntryPoint("broken", "b:main", load_error=ModuleNotFoundError("missing")),
        FakeEntryPoint("notfn", "c:VALUE", fn=123),
    ]
    patch_entry_points(monkeypatch, eps)

    for name, fragment in (("nope", "未找到"), ("dup", "重复"),
                           ("broken", "missing"), ("notfn", "不可调用")):
        try:
            plugins.load_plugin(name)
        except ValueError as exc:
            assert fragment in str(exc)
        else:
            raise AssertionError(f"expected ValueError for {name}")


def test_plugins_list_json_contains_builtin_commands_and_plugins(monkeypatch, capsys):
    mod = load_script("plugins")
    patch_entry_points(monkeypatch, [
        FakeEntryPoint("demo", "demo_mod:main", lambda argv: 0, dist="demo-dist"),
    ])

    rc = mod.main(["list", "--json"])
    out = capsys.readouterr().out
    payload = json.loads(out)

    assert rc == 0
    assert [r["name"] for r in payload["builtin"]] == list(cli.COMMANDS)
    assert json.loads(out)["plugins"] == [{
        "name": "demo", "module": "demo_mod:main", "dist": "demo-dist", "error": None,
    }]


def test_plugins_list_text_shows_builtins_and_error_plugin(monkeypatch, capsys):
    mod = load_script("plugins")
    patch_entry_points(monkeypatch, [
        FakeEntryPoint("bad", "bad_mod:main", load_error=ImportError("boom")),
    ])

    rc = mod.main(["list"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "convert" in out and "plugins" in out
    assert "bad" in out and "ERROR" in out and "boom" in out


def test_plugins_run_passes_args_and_returns_plugin_exit_code(monkeypatch, capsys):
    mod = load_script("plugins")
    seen = []

    def main(argv):
        seen.append(list(argv))
        print("plugin ran")
        return 7

    patch_entry_points(monkeypatch, [FakeEntryPoint("echo", "echo_mod:main", main)])

    rc = mod.main(["run", "echo", "--flag", "value"])
    out = capsys.readouterr().out

    assert rc == 7
    assert seen == [["--flag", "value"]]
    assert "plugin ran" in out


def test_plugins_run_unknown_plugin_clean_error(monkeypatch, capsys):
    mod = load_script("plugins")
    patch_entry_points(monkeypatch, [])
    rc = mod.main(["run", "missing"])
    err = capsys.readouterr().err
    assert rc == 1
    assert "未找到插件" in err and "Traceback" not in err


def test_plugins_run_plugin_exception_clean_error(monkeypatch, capsys):
    mod = load_script("plugins")

    def boom(argv):
        raise RuntimeError("kaboom")

    patch_entry_points(monkeypatch, [FakeEntryPoint("boom", "boom_mod:main", boom)])
    rc = mod.main(["run", "boom"])
    err = capsys.readouterr().err
    assert rc == 1
    assert "RuntimeError" in err and "kaboom" in err and "Traceback" not in err


def test_plugins_run_requires_name_and_rejects_unknown_subcommand(capsys):
    mod = load_script("plugins")
    assert mod.main(["run"]) == 2
    assert "用法" in capsys.readouterr().err
    assert mod.main(["bogus"]) == 2
    assert "未知子命令" in capsys.readouterr().err


def test_example_wordcount_plugin(tmp_path, capsys):
    path = REPO_ROOT / "examples" / "plugins" / "wordcount.py"
    spec = importlib.util.spec_from_file_location("omdt_test_example_wordcount", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sample = tmp_path / "sample.txt"
    sample.write_text("hello world\n中文 测试 词数\n", encoding="utf-8")

    rc = mod.main([str(sample)])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "5"

    rc = mod.main([str(tmp_path / "missing.txt")])
    assert rc == 1
    assert "无法读取" in capsys.readouterr().err
