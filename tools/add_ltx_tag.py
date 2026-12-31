#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/add_ltx_tag.py —— 薄 CLI：给 /ltx 条件命中的影片批量添加「LTX破解」标签。

核心逻辑位于 avbook/etl/ltx.py（维护/构建期基座补标工具，直接写主库 movie_tags；
用户标签覆盖请通过站点详情页编辑，覆盖只写用户库不写主库）。

用法：
  .venv\\Scripts\\python.exe tools/add_ltx_tag.py                 # 预览（只读）
  .venv\\Scripts\\python.exe tools/add_ltx_tag.py --apply         # 实际写入
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from avbook.etl.ltx import add_ltx_tag, apply_ltx_tag, main  # noqa: E402,F401

__all__ = ["add_ltx_tag", "apply_ltx_tag", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
