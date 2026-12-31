"""
演员查询、类型计数与叠加用户覆盖后的演员标签统计（全部显式接收 con / ov / catalog / cache）。
"""
from __future__ import annotations
import logging
import sqlite3

from avbook import taxonomy
from avbook.filtering import FilterSpec
from avbook.tagcatalog import TagCatalog
from avbook.tags_overlay import TagOverrideSnapshot

from .filters import assemble_where, build_where

logger = logging.getLogger(__name__)


def get_actors_by_ids(con, ids: "list[str]") -> "dict[str, dict]":
    """按 ID 批量取演员信息（用于收藏演员列表展示）。"""
    if not ids:
        return {}
    out: dict = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        ph = ",".join("?" * len(chunk))
        rows = con.execute(
            f"SELECT actor_id, name, gender, avatar_url FROM actors WHERE actor_id IN ({ph})",
            chunk).fetchall()
        for r in rows:
            d = dict(r)
            out[d["actor_id"]] = d
    return out


def get_actor(con, aid: str) -> "dict | None":
    row = con.execute("SELECT actor_id, name, gender, avatar_url FROM actors WHERE actor_id=?", (aid,)).fetchone()
    return dict(row) if row else None


def actor_movie_count(con, actor_id: str, mtype=None, *, cache, stamp) -> int:
    """演员参演影片数（演员页头部「N 部影片」统计；mtype 非空时只统计该类别）。"""
    try:
        t_int = None if mtype is None else int(mtype)
    except (TypeError, ValueError):
        t_int = None
    key = f"actor_movies:{stamp}:{actor_id}:{t_int}"

    def _load():
        try:
            if t_int is not None:
                return con.execute(
                    "SELECT count(DISTINCT ma.movie_id) FROM movie_actors ma "
                    "JOIN movies m ON m.id=ma.movie_id WHERE ma.actor_id=? AND m.type=?",
                    (actor_id, t_int)).fetchone()[0]
            return con.execute(
                "SELECT count(DISTINCT movie_id) FROM movie_actors WHERE actor_id=?",
                (actor_id,)).fetchone()[0]
        except sqlite3.Error as exc:
            logger.warning("演员作品数查询失败 %s: %s", actor_id, exc)
            return 0
    return cache.get_or_load(key, _load, ttl=600)


def actor_type_counts(con, actor_id: str, *, cache, stamp) -> "dict[int, int]":
    """演员各类型参演影片数 {type: 影片数}（演员页类型切换 / 默认类型推断）。"""
    def _load():
        try:
            rows = con.execute(
                "SELECT m.type, count(DISTINCT m.id) FROM movie_actors ma "
                "JOIN movies m ON m.id=ma.movie_id WHERE ma.actor_id=? GROUP BY m.type",
                (actor_id,)).fetchall()
        except sqlite3.Error as exc:
            logger.warning("演员类型计数查询失败 %s: %s", actor_id, exc)
            return {}
        out: dict = {}
        for t, c in rows:
            try:
                out[int(t)] = int(c)
            except (TypeError, ValueError):
                continue
        return out
    return dict(cache.get_or_load(f"actor_types:{stamp}:{actor_id}", _load, ttl=600))


def actor_primary_type(con, actor_id: str, *, cache, stamp) -> int:
    """演员的默认类别：作品数最多的 type（并列取较小 type）；无作品返回 0。"""
    counts = actor_type_counts(con, actor_id, cache=cache, stamp=stamp)
    if not counts:
        return 0
    return max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]


def _effective_tag_counts_for_map(mid_base_map: dict, ov_snap, catalog, by_concept: bool) -> dict:
    """基于覆盖快照对影片基座标签集合做统一修正后统计标签/概念出现次数（按影片去重）。"""
    counts: dict[str, set] = {}
    for mid, base_set in mid_base_map.items():
        add_set, rm_set = ov_snap.add_remove_for(mid)
        eff_ids = (set(base_set) - set(rm_set)) | set(add_set)
        for tid in eff_ids:
            info = catalog.tag_type_and_name(tid)
            if info is None:
                continue
            ttype, tname = info
            k = taxonomy.concept_of(int(ttype), str(tname)) if by_concept else str(tname)
            counts.setdefault(k, set()).add(mid)
    return {k: len(v) for k, v in counts.items()}


def _fetch_base_tags_for_movies(con, movie_ids: "list[str]") -> dict[str, set]:
    mid_base_map: dict[str, set] = {str(mid): set() for mid in movie_ids}
    for i in range(0, len(movie_ids), 500):
        chunk = movie_ids[i:i + 500]
        ph = ",".join("?" * len(chunk))
        rows = con.execute(
            f"SELECT movie_id, tag_id FROM movie_tags WHERE movie_id IN ({ph})", chunk).fetchall()
        for mid, tid in rows:
            if tid is not None:
                mid_base_map.setdefault(str(mid), set()).add(tid)
    return mid_base_map


def _actor_effective_tag_aggregate(con, actor_id: str, t_int: "int | None", by_concept: bool,
                                   *, ov: TagOverrideSnapshot, catalog: TagCatalog) -> dict:
    """演员作品的有效标签计数：拉取演员作品基座 tag_id 后用同一覆盖快照在内存修正。"""
    try:
        if t_int is not None:
            movie_ids = [r[0] for r in con.execute(
                "SELECT DISTINCT ma.movie_id FROM movie_actors ma "
                "JOIN movies m ON m.id=ma.movie_id WHERE ma.actor_id=? AND m.type=?",
                (actor_id, t_int)).fetchall()]
        else:
            movie_ids = [r[0] for r in con.execute(
                "SELECT DISTINCT movie_id FROM movie_actors WHERE actor_id=?",
                (actor_id,)).fetchall()]
        mid_base_map = _fetch_base_tags_for_movies(con, [str(m) for m in movie_ids]) if movie_ids else {}
    except sqlite3.Error as exc:
        logger.warning("演员标签聚合查询失败 %s: %s", actor_id, exc)
        return {}
    return _effective_tag_counts_for_map(mid_base_map, ov, catalog, by_concept)


def actor_label_counts(con, actor_id: str, mtype=None, *, ov: TagOverrideSnapshot,
                       catalog: TagCatalog, cache, stamp) -> "dict[str, int]":
    """演员页分类标签统计：把演员参演影片的有效标签按跨类型概念聚合，并按影片去重。"""
    try:
        t_int = None if mtype is None else int(mtype)
    except (TypeError, ValueError):
        t_int = None
    key = f"actor_labels:{stamp}:{ov.version}:{actor_id}:{t_int}"
    return dict(cache.get_or_load(
        key, lambda: _actor_effective_tag_aggregate(con, actor_id, t_int, by_concept=True, ov=ov, catalog=catalog),
        ttl=600))


def actor_tag_counts(con, actor_id: str, *, ov: TagOverrideSnapshot, catalog: TagCatalog,
                     cache, stamp) -> "dict[str, int]":
    """演员参演影片的有效标签计数（tag_name → 数量，含用户覆盖叠加）。"""
    key = f"actor_tags:{stamp}:{ov.version}:{actor_id}"
    return dict(cache.get_or_load(
        key, lambda: _actor_effective_tag_aggregate(con, actor_id, None, by_concept=False, ov=ov, catalog=catalog),
        ttl=600))


def actor_result_tag_counts(con, actor_id: str, t_values, mtype=None, *, ov: TagOverrideSnapshot,
                            catalog: TagCatalog, cache, stamp) -> "dict[str, int]":
    """演员当前筛选结果集中出现的有效标签（concept_id → 影片数）。

    同时正确计入用户 add 的标签与被 remove 剔除的基座标签，与实际筛选结果一致。
    """
    tkey = ",".join(str(x) for x in t_values) if isinstance(t_values, (list, tuple)) else str(t_values or "")
    tkey = tkey.strip()
    if not tkey:
        return {}
    try:
        t_int = None if mtype is None else int(mtype)
    except (TypeError, ValueError):
        t_int = None
    key = f"actor_result_tags:{stamp}:{ov.version}:{actor_id}:{t_int}:{tkey}"

    def _load():
        t_spec = FilterSpec(
            mtype=t_int, actor_id=actor_id,
            t_values=tuple(x for x in tkey.split(",") if x))
        wc = build_where(con, t_spec, ov=ov, catalog=catalog)
        if any(not g for g in wc.tag_groups):
            return {}
        sql_where, tail_params = assemble_where(wc.clauses, wc.params, wc.tag_groups, ov)
        ps: list = [actor_id] + tail_params
        try:
            rows = con.execute(
                f"SELECT DISTINCT m.id FROM movies m "
                f"JOIN movie_actors ma ON ma.movie_id=m.id AND ma.actor_id=? {sql_where}", ps).fetchall()
            mids = [str(r[0]) for r in rows]
            mid_base_map = _fetch_base_tags_for_movies(con, mids) if mids else {}
        except sqlite3.Error as exc:
            logger.warning("演员标签统计查询失败 %s: %s", actor_id, exc)
            return {}
        return _effective_tag_counts_for_map(mid_base_map, ov, catalog, by_concept=True)
    return dict(cache.get_or_load(key, _load, ttl=300))


def get_movie_counts(con, ids: "list[str]") -> "dict[str, int]":
    """批量查询多个演员的参演影片数 {actor_id: count}（单条 GROUP BY SQL，消除 N+1）。"""
    uniq = list(dict.fromkeys(str(x) for x in (ids or ()) if str(x or "").strip()))
    out: dict = {x: 0 for x in uniq}
    if not uniq:
        return out
    for i in range(0, len(uniq), 500):
        chunk = uniq[i:i + 500]
        ph = ",".join("?" * len(chunk))
        rows = con.execute(
            f"SELECT actor_id, count(DISTINCT movie_id) FROM movie_actors "
            f"WHERE actor_id IN ({ph}) GROUP BY actor_id", chunk).fetchall()
        for aid, c in rows:
            out[str(aid)] = int(c or 0)
    return out
