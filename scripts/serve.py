# -*- coding: utf-8 -*-
"""`serve` 子命令入口：转发到同目录的 serve_http.py（本地 HTTP API）。"""
import os
import runpy

if __name__ == "__main__":
    runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "serve_http.py"),
                   run_name="__main__")
