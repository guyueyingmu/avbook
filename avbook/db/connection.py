"""主库只读连接工厂。

主库始终以 `mode=ro` + `PRAGMA query_only=1` 打开；连接生命周期由 `CatalogRepo.session()` 管理，
db 子模块的查询函数全部显式接收 `con` 参数，不使用任何隐式全局连接。
"""
from __future__ import annotations
import sqlite3
from pathlib import Path


def open_readonly(db_path) -> sqlite3.Connection:
    """打开一个全新的主库严格只读连接（调用方负责关闭）。"""
    p = Path(db_path).expanduser().resolve()
    uri = f"file:{p.as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=10, check_same_thread=False,
                          isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=1")
    con.execute("PRAGMA cache_size=-64000")
    con.execute("PRAGMA temp_store=MEMORY")
    con.execute("PRAGMA busy_timeout=8000")
    return con
