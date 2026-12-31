"""avbook/etl/ —— 展示库构建 ETL 包（解析 / 物化 / 增量 / 标签覆盖校验 / 管线编排）。"""
from __future__ import annotations

from .pipeline import build_site_db  # noqa: F401
