# -*- coding: utf-8 -*-
"""`dedupe` 子命令入口：转发到同目录的 dedupe_md.py。

脚本实现保持独立形态（`python scripts/dedupe_md.py` 可直接运行），
CLI 子命令名按仓库约定与脚本同名，这里只做薄转发。
"""
import importlib.util
import sys
from pathlib import Path


def _load():
    here = Path(__file__).resolve().parent
    spec = importlib.util.spec_from_file_location(
        "omni_md_toolkit_scripts_dedupe_md", here / "dedupe_md.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv=None):
    return _load().main(argv)


if __name__ == "__main__":
    sys.exit(main())
