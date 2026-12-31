"""avbook/userdb/ —— 用户状态库包（WAL 模式独立 SQLite 库）。

模块只有两个：
- `core.py`：常量、参数校验、连接生命周期、`_write_tx()` 写事务、WAL checkpoint、版本化迁移；
- `store.py`：`UserStore`（继承 `UserCore`）承载全部个人库用例（标记/清单/收藏/设置/标签覆盖）。

通过 `UserStore(db_path)` 实例使用：一个实例绑定一个用户库文件，连接、锁与写版本号均归属实例。
"""
from __future__ import annotations
from .core import (
    ACTOR_ID_RE, ENTITY_ID_RE, ENTITY_KINDS, FAVORITE_TAGS_MAX_ITEMS, FAVORITE_TAG_NAME_MAX,
    LIST_NAME_MAX, MOVIE_ID_RE, NAVBAR_DEFAULT_ITEMS, NAVBAR_HREF_MAX, NAVBAR_LABEL_MAX,
    NAVBAR_MAX_ITEMS, PER_PAGE, TOOLBAR_DEFAULT_ITEMS, TOOLBAR_HREF_MAX, TOOLBAR_LABEL_MAX,
    TOOLBAR_MAX_ITEMS, USER_DB_VERSION, UserCore,
)
from .store import UserStore

__all__ = [
    "UserStore", "UserCore", "USER_DB_VERSION",
    "ACTOR_ID_RE", "ENTITY_ID_RE", "ENTITY_KINDS", "FAVORITE_TAGS_MAX_ITEMS",
    "FAVORITE_TAG_NAME_MAX", "LIST_NAME_MAX", "MOVIE_ID_RE", "NAVBAR_DEFAULT_ITEMS",
    "NAVBAR_HREF_MAX", "NAVBAR_LABEL_MAX", "NAVBAR_MAX_ITEMS", "PER_PAGE",
    "TOOLBAR_DEFAULT_ITEMS", "TOOLBAR_HREF_MAX", "TOOLBAR_LABEL_MAX", "TOOLBAR_MAX_ITEMS",
]
