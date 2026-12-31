"""纯视图上下文与演员统计模型：只包含纯数据与内存查表方法，无任何回调/IO/配置读取。

views/ 包只依赖本模块与 constants / filtering / taxonomy，绝不 import db、userdb、sqlite3 或 config。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

from avbook import constants as app_constants


def _type_key(t_int) -> "int | None":
    try:
        return int(t_int)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class PanelLookup:
    """预构建的标签/面板纯查表映射（由 TagCatalog 一次性导出，视图侧零计算解析）。"""
    tid_by_panel_val: Mapping[tuple[int, str, str], str] = field(default_factory=dict)
    item_by_tag: Mapping[tuple[int, str], tuple[str, str]] = field(default_factory=dict)
    label_by_tag: Mapping[tuple[int, str], str] = field(default_factory=dict)
    tid_by_value: Mapping[tuple[int, str], str] = field(default_factory=dict)
    tag_by_name: Mapping[tuple[int, str], str] = field(default_factory=dict)


@dataclass(frozen=True)
class ActorContextVM:
    """演员页统计预取数据（由 services 层一次性查询组装，视图只读）。"""
    label_counts: Mapping = field(default_factory=dict)
    result_tag_counts: Mapping = field(default_factory=dict)
    movie_count: int = 0
    type_counts: Mapping = field(default_factory=dict)


def _default_nav_items() -> list:
    return [dict(x) for x in app_constants.NAVBAR_DEFAULT_ITEMS]


@dataclass(frozen=True)
class ViewContext:
    tag_id_to_name: Mapping[str, str] = field(default_factory=dict)
    panel_lookup: PanelLookup = field(default_factory=PanelLookup)

    nav_items: Sequence = field(default_factory=_default_nav_items)
    toolbar_buttons: Sequence = field(default_factory=tuple)
    fav_tag_ids: frozenset | set = field(default_factory=frozenset)

    db_name: str = "javdb.db"
    per_page: int = app_constants.DEFAULT_PER_PAGE
    target_base: str = app_constants.TARGET_BASE_DEFAULT
    # 评论区（giscus）配置；None 表示评论区关闭（views 不读配置，由 presenter 预取后传入）
    giscus: "Mapping[str, str] | None" = None

    def resolve_tag(self, t_int, tag) -> "str | None":
        key = _type_key(t_int)
        raw = str(tag or "").strip()
        if key is None or not raw:
            return None
        return self.panel_lookup.tag_by_name.get((key, raw))

    def panel_item(self, t_int, tag_id) -> "tuple[str, str] | None":
        key = _type_key(t_int)
        if key is None:
            return None
        return self.panel_lookup.item_by_tag.get((key, str(tag_id or "")))

    def panel_label(self, t_int, tag_id) -> "str | None":
        key = _type_key(t_int)
        if key is None:
            return None
        return self.panel_lookup.label_by_tag.get((key, str(tag_id or "")))

    def panel_tid(self, t_int, val) -> "str | None":
        key = _type_key(t_int)
        if key is None:
            return None
        return self.panel_lookup.tid_by_value.get((key, str(val)))

    def resolve_panel(self, t_int, p, x) -> "str | None":
        key = _type_key(t_int)
        if key is None:
            return None
        return self.panel_lookup.tid_by_panel_val.get((key, str(p), str(x)))


def default_context() -> ViewContext:
    """纯默认上下文（不读取数据库/配置文件，供纯组件直接调用）。"""
    return ViewContext()
