"""avbook/db/ —— 主库只读查询包。

对外只暴露 `CatalogRepo`（请求级会话与查询入口）与 `open_readonly`（只读连接工厂）。
"""
from __future__ import annotations
from .connection import open_readonly
from .repo import CatalogRepo

__all__ = ["CatalogRepo", "open_readonly"]
