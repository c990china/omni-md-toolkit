# -*- coding: utf-8 -*-
"""`ingest` 子命令入口：委托给同目录的 ingest_manifest.py（保持既有同名脚本约定）。"""
import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    script = Path(__file__).resolve().with_name("ingest_manifest.py")
    sys.argv = [str(script), *sys.argv[1:]]
    runpy.run_path(str(script), run_name="__main__")
