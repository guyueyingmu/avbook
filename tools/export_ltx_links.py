#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/export_ltx_links.py —— 薄 CLI：导出主库中所有 LTX 破解下载链接。

核心逻辑位于 avbook/etl/ltx_export.py。只读打开主库，不写任何数据库；
每部电影只导出 LTX 链接，默认输出 CSV（带元信息）+ TXT（纯链接每行一条）。

用法：
  .venv\\Scripts\\python.exe tools\\export_ltx_links.py                  # 导出全部（默认 csv+txt）
  .venv\\Scripts\\python.exe tools\\export_ltx_links.py --one-per-movie  # 每部只取最新一条
  .venv\\Scripts\\python.exe tools\\export_ltx_links.py --report-unmatched
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from avbook.etl.ltx_export import export_ltx_links, is_ltx_link_name, main  # noqa: E402,F401

__all__ = ["export_ltx_links", "is_ltx_link_name", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
