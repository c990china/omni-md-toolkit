"""``python -m omni_md_toolkit`` 等价于 ``omni-md-toolkit``。"""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
