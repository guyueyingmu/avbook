"""
标签展示视图查询（显式接收 con / 覆盖快照 ov / TagCatalog）。

本模块不持有连接或词表：调用方从 CatalogRepo 取得 `con`、`repo.overrides()`、`repo.catalog()` 传入。
"""
from __future__ import annotations

import logging
import sqlite3

from avbook import taxonomy
from avbook.tags_overlay import TagOverrideSnapshot
from avbook.tagcatalog import TagCatalog

logger = logging.getLogger(__name__)


def get_base_tag_rows(con, mid: str) -> "list[dict]":
    """影片主库原始基座标签（未叠加用户覆盖），按标签名排序。"""
    rows = con.execute(
        "SELECT t.tag_id, t.name FROM movie_tags mt JOIN tags t ON t.tag_id=mt.tag_id "
        "WHERE mt.movie_id=? ORDER BY t.name", (mid,)).fetchall()
    return [{"tag_id": r[0], "name": r[1]} for r in rows]


def get_tags(con, mid: str, ov: TagOverrideSnapshot, catalog: TagCatalog) -> "list[str]":
    """影片当前有效标签名（主库基座叠加用户覆盖后的结果）。"""
    return [r["name"] for r in get_tag_rows(con, mid, ov, catalog)]


def get_tag_rows(con, mid: str, ov: TagOverrideSnapshot, catalog: TagCatalog) -> "list[dict]":
    """影片当前有效标签（主库基座叠加用户覆盖后的结果），按标签名排序。"""
    base_rows = get_base_tag_rows(con, mid)
    add_set, rm_set = ov.add_remove_for(mid)
    return tag_view(base_rows, {"add": add_set, "remove": rm_set}, catalog)[0]


def resolve_tag_overrides(items, catalog: TagCatalog, mtype=None) -> "dict":
    """把覆盖记录列表解析为当前主库有效 tag_id（纯内存计算）。"""
    from avbook import tags_overlay
    out: dict = {"add": [], "remove": [], "names": {}}
    seen: set = set()
    for it in items or ():
        if not isinstance(it, dict):
            continue
        action = it.get("action")
        if action not in ("add", "remove"):
            continue
        target = tags_overlay.resolve_override_tid(
            str(it.get("tag_id") or ""), str(it.get("tag_name") or ""), mtype, catalog)
        if target is None or (target, action) in seen:
            continue
        seen.add((target, action))
        out[action].append(target)
        out["names"][target] = catalog.tag_id_to_name().get(target, str(it.get("tag_name") or ""))
    return out


def tag_view(base_rows, ov, catalog: TagCatalog) -> "tuple[list[dict], list[dict], list[str]]":
    """详情页标签视图：输入基座标签行 base_rows 与覆盖 {add, remove}，返回 (有效标签, 被移除, 基座id列表)。"""
    add_set = {str(x) for x in (ov.get("add") or ())}
    remove_set = {str(x) for x in (ov.get("remove") or ())}
    id_to_name = catalog.tag_id_to_name()
    base_map = {r["tag_id"]: r["name"] for r in (base_rows or ())}
    eff_set = ((set(base_map) - remove_set) | add_set)
    out: list = []
    for tid in eff_set:
        nm = base_map.get(tid) or id_to_name.get(tid)
        if nm is None:
            continue
        is_user_only = (tid not in base_map) or (tid in add_set and tid in remove_set)
        out.append({"tag_id": tid, "name": nm, "source": "user" if is_user_only else "main"})
    removed: list = []
    for tid in sorted((set(base_map) & remove_set) - add_set):
        removed.append({"tag_id": tid, "name": base_map[tid], "source": "main"})
    out.sort(key=lambda x: x["name"])
    removed.sort(key=lambda x: x["name"])
    base_ids = sorted(base_map.keys())
    return out, removed, base_ids


def detail_tag_categories(mtype, effective_ids, base_ids, catalog: TagCatalog) -> "list[dict]":
    """详情页标签编辑面板：按影片类别返回分类标签及选中状态（仅主库 tags 里存在的标签）。"""
    try:
        t_int = int(mtype)
    except (TypeError, ValueError):
        t_int = 0
    eff = {str(x) for x in (effective_ids or ())}
    base = {str(x) for x in (base_ids or ())}
    id_to_name = catalog.tag_id_to_name()
    cats: list = []
    seen_ids: set = set()
    for cat in taxonomy.panel(t_int)["categories"]:
        if cat.get("kind") != "tag":
            continue
        items = []
        for x in cat["items"]:
            tag = str(x.get("tag") or "")
            if not tag:
                continue
            value = str(x.get("value") or "")
            tid = (catalog.panel_value_tag(t_int, value) or taxonomy.tag_id(t_int, value))
            if tid not in id_to_name or tid in seen_ids:
                continue
            seen_ids.add(tid)
            items.append({
                "tag_id": tid,
                "label": x["label"],
                "value": value,
                "checked": tid in eff,
                "base": tid in base,
            })
        if items:
            cats.append({"param": cat["param"], "label": cat["label"], "tags": items})
    extra = []
    for tid in sorted(eff | base):
        if tid in seen_ids:
            continue
        nm = id_to_name.get(tid)
        if nm is None:
            continue
        seen_ids.add(tid)
        extra.append({
            "tag_id": tid,
            "label": nm,
            "value": "",
            "checked": tid in eff,
            "base": tid in base,
        })
    if extra:
        cats.append({"param": "other", "label": "其他标签", "tags": extra})
    return cats


def favorite_tag_categories(selected_ids=(), *, catalog: TagCatalog) -> "list[dict]":
    """设置页「我喜欢的标签」候选项：按类别 + 筛选面板分组列出主库现有标签，并标记已选状态。"""
    from avbook.constants import TYPE_NAMES
    sel = {str(x) for x in (selected_ids or ())}
    id_to_name = catalog.tag_id_to_name()
    out: list = []
    seen: set = set()
    for t_int in sorted(TYPE_NAMES):
        tname = TYPE_NAMES.get(t_int) or str(t_int)
        for cat in detail_tag_categories(t_int, [], [], catalog):
            tags = []
            for x in cat["tags"]:
                tid = x["tag_id"]
                if tid in seen:
                    continue
                seen.add(tid)
                tags.append({
                    "tag_id": tid,
                    "label": x["label"],
                    "checked": tid in sel,
                })
            if tags:
                out.append({"label": f"{tname} · {cat['label']}", "tags": tags})
    extra = []
    for tid in sorted(sel):
        if tid in seen:
            continue
        nm = id_to_name.get(tid)
        if nm is None:
            continue
        seen.add(tid)
        extra.append({"tag_id": tid, "label": nm, "checked": True})
    if extra:
        out.append({"label": "其他已选标签", "tags": extra})
    return out


def tag_cloud(con, limit: int, cache, stamp) -> "list[tuple[str, int]]":
    def _load():
        try:
            rows = con.execute(
                "SELECT t.name, count(*) c FROM movie_tags mt "
                "JOIN tags t ON t.tag_id=mt.tag_id "
                "GROUP BY t.name ORDER BY c DESC LIMIT ?",
                (limit,)).fetchall()
            return [(r[0], r[1]) for r in rows]
        except sqlite3.Error as exc:
            logger.warning("标签云查询失败: %s", exc)
            return []
    return list(cache.get_or_load(f"tagcloud:{stamp}:{limit}", _load, ttl=600))
