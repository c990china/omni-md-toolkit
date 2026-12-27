# 示例插件

`wordcount.py` 是一个最小的第三方插件：入口函数签名为 `main(argv: list[str]) -> int`，
返回退出码（0 成功）。

## 如何打包注册

在插件自己的项目 `pyproject.toml` 中声明 entry point，分组名固定为
`omni_md_toolkit.commands`：

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "omni-wordcount-plugin"
version = "0.1.0"

[project.entry-points."omni_md_toolkit.commands"]
wordcount = "omni_wordcount_plugin.wordcount:main"
```

将 `wordcount.py` 放进可导入的包（例如 `omni_wordcount_plugin/wordcount.py`），
然后 `pip install -e .`。之后在 omni-md-toolkit 中即可发现并调用：

```bash
omni-md-toolkit plugins list
omni-md-toolkit plugins run wordcount "报告.md"
```

`plugins list` 会列出内置子命令和已发现插件（支持 `--json`）；`plugins run <name> [args…]`
会把剩余参数原样传给插件的 `main(argv)`。插件重名或导入报错不会让列表命令崩溃，
会以 ERROR 项展示。
