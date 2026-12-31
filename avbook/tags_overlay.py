"""有效标签唯一真相源：用户覆盖不可变快照（TagOverrideSnapshot）与有效标签 SQL 生成。

核心公式（对影片 m）：有效标签 Eff(m) = (基座 Base(m) - Remove(m)) ∪ Add(m)。
用户库 movie_tag_overrides 主键 (movie_id, tag_id) 保证同一影片同一标签只有一条覆盖，
快照将覆盖预先解析为当前主库合法 tag_id，供：
  1) 详情页 / 标签行：直接按 movie_id 在内存做集合差并；
  2) 列表筛选 / 排除 / count / 演员过滤：生成基于主库 movie_tags 的纯单库 SQL（不 ATTACH 用户库）；
  3) 演员统计：在基座聚合基础上用同一快照修正。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping

from avbook import taxonomy
from avbook.tagcatalog import TagCatalog

logger = logging.getLogger(__name__)


def resolve_override_tid(tid: str, nm: str, mtype, catalog: TagCatalog) -> "str | None":
    """把一条用户覆盖记录的 (tag_id, tag_name) 解析为当前主库合法 tag_id。

    纯内存函数（不查 SQL、不写库）；无法确定目标时返回 None，由调用方决定保留原记录还是跳过展示。
    """
    tid = str(tid or "").strip()
    nm = str(nm or "").strip()
    t_int = None
    if mtype is not None:
        try:
            t_int = int(mtype)
        except (TypeError, ValueError):
            t_int = None

    tid_info = catalog.tag_type_and_name(tid)
    tid_by_nm = catalog.name_lookup_tid(nm, t_int)

    if tid_info is not None and (t_int is None or tid_info[0] == t_int):
        # tag_id 存在时默认采信；若保存的 tag_name 明确指向本类别另一个现存标签（如数字 ID 被复用），
        # 优先按名称重映射，避免覆盖被贴到错误标签上。
        if tid_by_nm and tid_by_nm != tid:
            nm_info = catalog.tag_type_and_name(tid_by_nm)
            if nm_info is not None and (t_int is None or nm_info[0] == t_int):
                return tid_by_nm
        return tid

    if tid.startswith("t") and ":" in tid:
        head = tid[1:tid.index(":")]
        # 形如 t{type}:<值>：若后半段是纯数字，视为目标站数字 ID 格式，主库已无此标签则不做名字猜测
        if head.isdigit() and tid.split(":", 1)[1].isdigit():
            return None

    target = tid_by_nm
    if target is None:
        parsed = taxonomy.parse_tag_id(tid)
        if parsed and parsed[1]:
            pt, pn = parsed
            if t_int is None or pt == t_int:
                target = catalog.name_lookup_tid(pn, pt)
    if target is None and t_int is not None and tid:
        # 旧记录 tag_id 是原始数字面板值：按本 type 面板值兜底
        target = catalog.panel_value_tag(t_int, tid)
    if target is not None:
        info = catalog.tag_type_and_name(target)
        if info is not None and t_int is not None and info[0] != t_int:
            return None
    return target


@dataclass(frozen=True)
class TagOverrideSnapshot:
    """不可变覆盖索引快照（所有映射与集合均只读）。"""

    version: object
    by_movie_add: Mapping[str, frozenset]
    by_movie_remove: Mapping[str, frozenset]
    by_tag_add: Mapping[str, frozenset]
    by_tag_remove: Mapping[str, frozenset]

    @classmethod
    def load(cls, raw_items, movie_types: Mapping[str, object], catalog: TagCatalog,
             version=None) -> "TagOverrideSnapshot":
        # 先按 (movie_id, 解析后 tag_id) 收敛唯一动作，从结构上保证同一片同一标签不会同时 add/remove
        resolved: dict[tuple[str, str], str] = {}
        for it in raw_items or ():
            mid = str(it.get("movie_id") or "").strip()
            action = it.get("action")
            if not mid or action not in ("add", "remove"):
                continue
            target = resolve_override_tid(it.get("tag_id"), it.get("tag_name"),
                                          movie_types.get(mid), catalog)
            if target is None:
                continue  # 当前主库无法解析：本次快照不生效，但用户库原记录保持不变
            resolved[(mid, target)] = action

        bm_add: dict[str, set[str]] = {}
        bm_rm: dict[str, set[str]] = {}
        bt_add: dict[str, set[str]] = {}
        bt_rm: dict[str, set[str]] = {}
        for (mid, tid), action in resolved.items():
            if action == "add":
                bm_add.setdefault(mid, set()).add(tid)
                bt_add.setdefault(tid, set()).add(mid)
            else:
                bm_rm.setdefault(mid, set()).add(tid)
                bt_rm.setdefault(tid, set()).add(mid)

        def wrap(d):
            return MappingProxyType({k: frozenset(v) for k, v in d.items() if v})

        return cls(
            version=version,
            by_movie_add=wrap(bm_add),
            by_movie_remove=wrap(bm_rm),
            by_tag_add=wrap(bt_add),
            by_tag_remove=wrap(bt_rm),
        )

    def add_remove_for(self, mid: str) -> "tuple[frozenset, frozenset]":
        return (self.by_movie_add.get(mid, frozenset()),
                self.by_movie_remove.get(mid, frozenset()))


# --------------------------------------------------------------------------
# 有效标签 SQL 条件生成（统一供列表包含、排除、count、交集与 LTX 排除调用）
# --------------------------------------------------------------------------
def tag_include_sql(ids, ov: TagOverrideSnapshot) -> "tuple[str, list]":
    """组内 OR 的有效标签包含条件：影片有效标签集合与 ids 至少有一个交集（SQL 含外层括号）。

    数学语义：Eff(m) ∩ G ≠ ∅
      ⟺ (存在 mt 行满足 tag_id∈G 且 (m.id, mt.tag_id) 未被 remove)  OR  (m.id 被 add 了 G 中标签)。
    """
    clean = sorted({str(x) for x in (ids or ()) if str(x or "").strip()})
    if not clean:
        return ("(0)", [])

    add_ids: set[str] = set()
    rm_pairs: set[tuple[str, str]] = set()
    for tid in clean:
        add_ids.update(ov.by_tag_add.get(tid, ()))
        for mid in ov.by_tag_remove.get(tid, ()):
            rm_pairs.add((mid, tid))
    add_sorted = sorted(add_ids)
    rm_sorted = sorted(rm_pairs)

    ph = ",".join("?" * len(clean))
    base_sql = f"EXISTS (SELECT 1 FROM movie_tags mt WHERE mt.movie_id=m.id AND mt.tag_id IN ({ph})"
    params: list = list(clean)
    if rm_sorted:
        vals_sql = ",".join("(?,?)" for _ in rm_sorted)
        base_sql += f" AND (mt.movie_id, mt.tag_id) NOT IN (VALUES {vals_sql})"
        for mid, tid in rm_sorted:
            params.extend([mid, tid])
    base_sql += ")"

    if add_sorted:
        add_ph = ",".join("?" * len(add_sorted))
        return (f"({base_sql} OR m.id IN ({add_ph}))", params + add_sorted)
    return (f"({base_sql})", params)


def tag_exclude_sql(ids, ov: TagOverrideSnapshot) -> "tuple[str, list]":
    """排除条件：影片有效标签集合不含 ids 中任何一个标签（包含条件的精确补集）。"""
    cond, params = tag_include_sql(ids, ov)
    if cond == "(0)":
        return ("(1)", [])
    return (f"(NOT {cond})", params)


def tag_intersect_subquery(tag_groups, ov: TagOverrideSnapshot) -> "tuple[str, list]":
    """多标签组（组间 AND、组内 OR）交集子查询，供稀疏组合查询优化路径使用。"""
    parts: list[str] = []
    all_params: list = []
    for ids in tag_groups:
        clean = sorted({str(x) for x in ids if str(x or "").strip()})
        if not clean:
            parts.append("(SELECT NULL WHERE 0)")
            continue
        add_ids: set[str] = set()
        rm_pairs: set[tuple[str, str]] = set()
        for tid in clean:
            add_ids.update(ov.by_tag_add.get(tid, ()))
            for mid in ov.by_tag_remove.get(tid, ()):
                rm_pairs.add((mid, tid))
        add_sorted = sorted(add_ids)
        rm_sorted = sorted(rm_pairs)

        ph = ",".join("?" * len(clean))
        base_sql = f"SELECT movie_id FROM movie_tags mt WHERE mt.tag_id IN ({ph})"
        p: list = list(clean)
        if rm_sorted:
            vals_sql = ",".join("(?,?)" for _ in rm_sorted)
            base_sql += f" AND (mt.movie_id, mt.tag_id) NOT IN (VALUES {vals_sql})"
            for mid, tid in rm_sorted:
                p.extend([mid, tid])
        sub = base_sql
        if add_sorted:
            add_sel = " UNION ".join(["SELECT ?"] * len(add_sorted))
            sub = f"{base_sql} UNION {add_sel}"
            p.extend(add_sorted)
        # 将 UNION 收进 FROM (...) 子查询内层括号，外层为合法 select-core 供 INTERSECT 连接
        parts.append(f"SELECT movie_id FROM (SELECT DISTINCT movie_id FROM ({sub}))")
        all_params.extend(p)
    return (" INTERSECT ".join(parts), all_params)


# --------------------------------------------------------------------------
# 快照构建与安全规范化（纯函数，显式接收连接 / UserStore / TagCatalog，不写主库）
# --------------------------------------------------------------------------
def build_override_snapshot(con, catalog: TagCatalog, user_store=None) -> TagOverrideSnapshot:
    """从主库连接与显式传入的 user_store 构建一次覆盖快照（纯读取，不隐式创建用户库文件）。"""
    udb_ver = user_store.user_data_version() if user_store is not None else None
    raw_items: list = []
    if user_store is not None and udb_ver and udb_ver[3]:  # 文件存在才读取
        raw_items = user_store.all_movie_tag_overrides()

    movie_types: dict = {}
    if raw_items:
        mids = sorted({str(it.get("movie_id") or "") for it in raw_items if it.get("movie_id")})
        for i in range(0, len(mids), 500):
            chunk = mids[i:i + 500]
            ph = ",".join("?" * len(chunk))
            for row in con.execute(f"SELECT id, type FROM movies WHERE id IN ({ph})", chunk):
                movie_types[str(row[0])] = row[1]

    version = (id(catalog), udb_ver)
    return TagOverrideSnapshot.load(raw_items, movie_types, catalog, version=version)


def normalize_user_overrides(user_store, catalog: TagCatalog, movie_types: Mapping) -> int:
    """非破坏式安全规范化：解析失败的记录原样保留；写前在线备份，单事务批量提交。

    只写传入的 user_store（用户库），绝不写主库。返回改写的影片数。
    """
    id_to_name = catalog.tag_id_to_name()
    if not id_to_name:
        logger.warning("主库标签词表为空，已跳过覆盖规范化以保护用户数据")
        return 0

    all_items = user_store.all_movie_tag_overrides()
    by_movie: dict = {}
    for it in all_items:
        by_movie.setdefault(it["movie_id"], []).append(it)
    if not by_movie:
        return 0

    rewrites: dict = {}
    for mid, rows in by_movie.items():
        if mid not in movie_types:
            continue  # 影片不在当前主库：原样保留
        mtype = movie_types.get(mid)
        direct_rows: list = []
        mapped_rows: list = []
        kept_rows: list = []
        for r in rows:
            orig_tid = str(r.get("tag_id") or "").strip()
            orig_nm = str(r.get("tag_name") or "").strip()
            action = r.get("action")
            if action not in ("add", "remove"):
                kept_rows.append((orig_tid, orig_nm, action))
                continue
            target = resolve_override_tid(orig_tid, orig_nm, mtype, catalog)
            if target is None:
                kept_rows.append((orig_tid, orig_nm, action))
            elif target == orig_tid:
                direct_rows.append((target, id_to_name.get(target, orig_nm), action))
            else:
                mapped_rows.append((target, id_to_name.get(target, orig_nm), action))
        merged: dict = {}
        for entry in direct_rows + kept_rows + mapped_rows:
            merged.setdefault(entry[0], entry)
        final_entries = sorted(merged.values(), key=lambda e: e[0])
        old_fp = sorted((str(r.get("tag_id") or ""), r.get("action")) for r in rows)
        new_fp = sorted((e[0], e[2]) for e in final_entries)
        if old_fp != new_fp:
            rewrites[mid] = final_entries

    if not rewrites:
        return 0
    user_store.backup(keep=5)
    user_store.rewrite_many_movie_tag_overrides(rewrites)
    logger.info("已安全规范化 %d 部影片的标签覆盖 tag_id（其余无法解析记录均原样保留）", len(rewrites))
    return len(rewrites)
