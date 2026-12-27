# -*- coding: utf-8 -*-
"""示例插件：统计文本词数（按空白分词，默认从 stdin 或指定文件读取）。

插件入口签名：``main(argv: list[str]) -> int``。
打包注册方式见同目录 README.md。
"""
import argparse
import sys


def build_parser():
    p = argparse.ArgumentParser(prog="wordcount", description="统计文本词数")
    p.add_argument("input", nargs="?", default=None, help="输入文本文件（缺省读 stdin）")
    return p


def main(argv):
    ns = build_parser().parse_args(argv)
    if ns.input is None:
        text = sys.stdin.read()
    else:
        try:
            with open(ns.input, "r", encoding="utf-8") as fh:
                text = fh.read()
        except OSError as exc:
            sys.stderr.write(f"错误：无法读取 {ns.input}：{exc}\n")
            return 1
    print(len(text.split()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
