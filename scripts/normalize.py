# -*- coding: utf-8 -*-
"""`normalize` 子命令入口：委托给同目录的 normalize_md.py（实现与独立脚本一致）。"""
import os
import runpy
import sys

TARGET = os.path.join(os.path.dirname(os.path.abspath(__file__)), "normalize_md.py")
runpy.run_path(TARGET, run_name="__main__")
