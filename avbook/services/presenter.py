"""视图上下文组装：从 AppContext 的 repo / users 一次性读取数据，组装纯数据 ViewContext（不含任何回调）。

所有数据通过显式或请求上下文解析出的 AppContext 实例读取，不依赖模块级全局 DB_PATH。
"""
from __future__ import annotations
import logging
import sqlite3
from avbook import app as app_mod, constants as app_constants, giscus as giscus_mod
from avbook.services.tags import resolve_favorite_tags
from avbook.services.theme import safe_theme_override
from avbook.views.context import PanelLookup, ViewContext

logger = logging.getLogger(__name__)


def build_view_context(app: "app_mod.AppContext | None" = None) -> ViewContext:
    """构建一次渲染共享的 ViewContext（词表映射只读引用缓存，用户设置预取）。"""
    a = app_mod.resolve_app(app)
    repo, users = a.repo, a.users
    try:
        nav_items = users.get_navbar_items()
    except sqlite3.Error as exc:
        logger.warning("导航栏设置读取失败，退回默认: %s", exc)
        nav_items = [dict(x) for x in app_constants.NAVBAR_DEFAULT_ITEMS]
    try:
        toolbar_buttons = users.get_toolbar_buttons()
    except sqlite3.Error as exc:
        logger.warning("工具栏设置读取失败: %s", exc)
        toolbar_buttons = []

    lookup = PanelLookup(**repo.catalog().view_lookup_tables())
    return ViewContext(
        tag_id_to_name=repo.catalog().tag_id_to_name(),
        panel_lookup=lookup,
        nav_items=tuple(dict(x) for x in nav_items),
        toolbar_buttons=tuple(dict(x) for x in toolbar_buttons),
        fav_tag_ids=frozenset(it["tag_id"] for it in resolve_favorite_tags(a)),
        db_name=a.settings.db_path.name,
        per_page=repo.per_page,
        target_base=a.target_base,
        giscus=giscus_mod.settings(config_path=a.settings.config_path,
                                   theme_override=safe_theme_override(users)),
    )
