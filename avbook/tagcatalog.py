"""主库标签词表不可变快照（TagCatalog）。

一次加载聚合主库 tags / panel_items / tag_aliases / concept_tags 与静态 taxonomy，
构建后全部映射通过 MappingProxyType 只读暴露；按主库文件身份缓存并原子替换，
绝不返回可变内部引用，也不在查询失败时伪造空词表。
"""
from __future__ import annotations

import sqlite3
import threading
from types import MappingProxyType
from typing import Mapping

from avbook import taxonomy


class TagCatalog:
    """只读标签词表 / 面板 / 别名 / 概念桥快照。"""

    def __init__(self, tag_rows, panel_rows, alias_rows, concept_rows) -> None:
        id_to_name: dict[str, str] = {}
        id_to_type: dict[str, int] = {}
        counts: dict[str, int] = {}
        by_type: dict[int, list[tuple[str, str]]] = {}
        for tid, t, name, cnt in tag_rows:
            tid_s = str(tid)
            t_i = int(t)
            nm = str(name)
            id_to_name[tid_s] = nm
            id_to_type[tid_s] = t_i
            counts[tid_s] = int(cnt or 0)
            by_type.setdefault(t_i, []).append((tid_s, nm))

        panel_val: dict[tuple[int, str, str], str] = {}
        panel_tag: dict[tuple[int, str], tuple[str, str, str]] = {}
        panel_by_value: dict[tuple[int, str], str] = {}
        panel0_val: dict[str, str] = {}
        for t, param, value, label, tid in panel_rows:
            t_i = int(t)
            p_s, v_s = str(param), str(value)
            panel_val[(t_i, p_s, v_s)] = tid
            panel_tag[(t_i, tid)] = (p_s, v_s, str(label))
            panel_by_value[(t_i, v_s)] = tid
            if t_i == 0:
                panel0_val[v_s] = tid

        by_key: dict[tuple[int, str], str] = {}
        for tid, t, name, _cnt in tag_rows:
            bkey = (int(t), str(name))
            prev = by_key.get(bkey)
            if prev is None or (-counts.get(tid, 0), tid) < (-counts.get(prev, 0), prev):
                by_key[bkey] = tid
        for (t_i, tid) in panel_tag:
            p_nm = id_to_name.get(tid)
            if p_nm:
                by_key[(t_i, p_nm)] = tid

        aliases: dict[tuple[int, str], str] = {}
        for t, raw, tid in alias_rows:
            aliases[(int(t), str(raw))] = tid

        concept_tags: dict[str, list[str]] = {}
        for cid, tid in concept_rows:
            concept_tags.setdefault(str(cid), []).append(tid)

        name_to_ids: dict[str, set[str]] = {}
        for tid, nm in id_to_name.items():
            name_to_ids.setdefault(nm, set()).add(tid)

        self._id_to_name = MappingProxyType(id_to_name)
        self._id_to_type = MappingProxyType(id_to_type)
        self._tag_counts = MappingProxyType(counts)
        self._by_type = MappingProxyType({t: tuple(rows) for t, rows in by_type.items()})
        self._by_key = MappingProxyType(by_key)
        self._aliases = MappingProxyType(aliases)
        self._panel_val = MappingProxyType(panel_val)
        self._panel_tag = MappingProxyType(panel_tag)
        self._panel_by_value = MappingProxyType(panel_by_value)
        self._panel0_val = MappingProxyType(panel0_val)
        self._concept_tags = MappingProxyType({k: tuple(v) for k, v in concept_tags.items()})
        self._name_to_ids = MappingProxyType({k: frozenset(v) for k, v in name_to_ids.items()})
        self._panel_ids_by_type: dict[int, frozenset[str]] = {}
        self._concept_type_memo: dict[tuple[str, int], tuple[str, ...]] = {}
        self._memo_lock = threading.Lock()

    @classmethod
    def from_connection(cls, con: sqlite3.Connection) -> "TagCatalog":
        """从主库连接严格加载词表（表不存在或列缺失时直接抛 sqlite3.Error）。"""
        tag_rows = con.execute("SELECT tag_id, type, name, movie_count FROM tags").fetchall()
        panel_rows = con.execute("SELECT type, param, value, label, tag_id FROM panel_items").fetchall()
        alias_rows = con.execute("SELECT type, raw_name, tag_id FROM tag_aliases").fetchall()
        concept_rows = con.execute("SELECT concept_id, tag_id FROM concept_tags").fetchall()
        return cls(tag_rows, panel_rows, alias_rows, concept_rows)

    # ---------------- 标签查询接口（纯内存） ----------------
    def tag_id_to_name(self) -> Mapping[str, str]:
        return self._id_to_name

    def tag_count(self, tag_id: str) -> int:
        return self._tag_counts.get(tag_id, 0)

    def tag_counts(self) -> Mapping[str, int]:
        return self._tag_counts

    def tag_ids_named(self, name: str) -> list[str]:
        """名称完全等于给定字符串的所有 tag_id（跨 type 排序返回）。"""
        return sorted(self._name_to_ids.get(str(name), frozenset()))

    def tag_type_and_name(self, tag_id: str) -> "tuple[int, str] | None":
        if tag_id not in self._id_to_name:
            return None
        return (self._id_to_type[tag_id], self._id_to_name[tag_id])

    def resolve_tag_id(self, mtype, name) -> "str | None":
        if mtype is None:
            return None
        try:
            t_int = int(mtype)
        except (TypeError, ValueError):
            return None
        raw = str(name or "").strip()
        if not raw:
            return None
        if self._id_to_type.get(raw) == t_int:
            return raw
        canon = taxonomy.canonical(t_int, raw)
        tid = self._by_key.get((t_int, canon))
        if tid:
            return tid
        return self._aliases.get((t_int, raw)) or self._aliases.get((t_int, canon))

    def name_lookup_tid(self, name, mtype=None) -> "str | None":
        """按规范名/别名查 tag_id；mtype=None 时仅当跨类型候选唯一才返回。"""
        nm = str(name or "").strip()
        if not nm:
            return None
        if mtype is not None:
            try:
                t_int = int(mtype)
            except (TypeError, ValueError):
                return None
            canon = taxonomy.canonical(t_int, nm)
            return (self._by_key.get((t_int, canon))
                    or self._aliases.get((t_int, nm))
                    or self._aliases.get((t_int, canon)))
        cands = {tid for (_t, n2), tid in self._by_key.items() if n2 == nm}
        if not cands:
            cands = {tid for (t, raw), tid in self._aliases.items() if raw == nm}
        return next(iter(cands)) if len(cands) == 1 else None

    def resolve_panel_value(self, mtype, param, value) -> "str | None":
        try:
            t_int = int(mtype)
        except (TypeError, ValueError):
            return None
        return self._panel_val.get((t_int, str(param), str(value)))

    def panel_tag_ids(self, mtype) -> set[str]:
        try:
            t_int = int(mtype)
        except (TypeError, ValueError):
            return set()
        with self._memo_lock:
            hit = self._panel_ids_by_type.get(t_int)
        if hit is not None:
            return set(hit)
        computed = frozenset(tid for (t, tid) in self._panel_tag if t == t_int)
        with self._memo_lock:
            self._panel_ids_by_type.setdefault(t_int, computed)
        return set(computed)

    def panel0_value_tag(self, value) -> "str | None":
        return self._panel0_val.get(str(value))

    def panel_value_tag(self, mtype, value) -> "str | None":
        try:
            t_int = int(mtype)
        except (TypeError, ValueError):
            return None
        return self._panel_by_value.get((t_int, str(value)))

    def concept_tag_ids_for_type(self, concept_id, mtype) -> list[str]:
        try:
            t_int = int(mtype)
        except (TypeError, ValueError):
            return self.concept_tag_ids(concept_id)
        key = (str(concept_id), t_int)
        with self._memo_lock:
            hit = self._concept_type_memo.get(key)
        if hit is not None:
            return list(hit)
        ids = tuple(tid for tid in self._concept_tags.get(str(concept_id), ())
                    if self._id_to_type.get(tid) == t_int)
        if not ids:
            ids = tuple(tid for tid, name in self._by_type.get(t_int, ())
                        if taxonomy.concept_of(t_int, name) == str(concept_id))
        with self._memo_lock:
            self._concept_type_memo.setdefault(key, ids)
        return list(ids)

    def concept_tag_ids(self, concept_id) -> list[str]:
        return list(self._concept_tags.get(str(concept_id), ()))

    def panel_item_for_tag(self, mtype, tag_id) -> "tuple[str, str] | None":
        try:
            t_int = int(mtype)
        except (TypeError, ValueError):
            return None
        hit = self._panel_tag.get((t_int, str(tag_id or "")))
        return (hit[0], hit[1]) if hit else None

    def panel_label_for_tag(self, mtype, tag_id) -> "str | None":
        try:
            t_int = int(mtype)
        except (TypeError, ValueError):
            return None
        hit = self._panel_tag.get((t_int, str(tag_id or "")))
        return hit[2] if hit else None

    def view_lookup_tables(self) -> dict[str, Mapping]:
        """导出供纯视图 ViewContext 使用的只读查表字典（一次构建，视图侧零 taxonomy 计算）。"""
        tag_by_name: dict[tuple[int, str], str] = {}
        for (t, name), tid in self._by_key.items():
            tag_by_name.setdefault((t, name), tid)
            canon = taxonomy.canonical(t, name)
            tag_by_name.setdefault((t, canon), tid)
        for (t, raw), tid in self._aliases.items():
            tag_by_name.setdefault((t, raw), tid)
            canon = taxonomy.canonical(t, raw)
            tag_by_name.setdefault((t, canon), tid)
        for tid, t in self._id_to_type.items():
            tag_by_name.setdefault((t, tid), tid)
        item_by_tag = {k: (v[0], v[1]) for k, v in self._panel_tag.items()}
        label_by_tag = {k: v[2] for k, v in self._panel_tag.items()}
        return {
            "tid_by_panel_val": self._panel_val,
            "item_by_tag": MappingProxyType(item_by_tag),
            "label_by_tag": MappingProxyType(label_by_tag),
            "tid_by_value": self._panel_by_value,
            "tag_by_name": MappingProxyType(tag_by_name),
        }


# TagCatalog 的实例缓存由持有它的 CatalogRepo 实例管理（不设置模块级全局缓存槽）。
