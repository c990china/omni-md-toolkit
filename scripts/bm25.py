#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``bm25`` 子命令入口：转交同目录的 bm25_search.py（完整实现见该脚本）。"""
import os
import runpy

if __name__ == "__main__":
    _target = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bm25_search.py")
    runpy.run_path(_target, run_name="__main__")
