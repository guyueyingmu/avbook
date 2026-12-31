"""
影片列表查询：游标 keyset 分页、尾页反向取数、预算早停扫描回退、count 缓存与 LTX 候选。

所有查询函数显式接收 `con`、覆盖快照 `ov` 与词表 `catalog`；缓存通过 `cache`（BoundedCache）传入。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import time

from avbook import tags_overlay
from avbook.constants import (
    DEFAULT_PER_PAGE, LTX_MAGNET_KEYWORD, LTX_MAGNET_SINCE, LTX_TAG_NAME,
    _MULTI_TAG_BUDGET_SEC, _MULTI_TAG_PROGRESS_STEPS, _MULTI_TAG_SELECTIVE_MAX,
)
from avbook.filtering import FilterSpec, SORTS
from avbook.tagcatalog import TagCatalog
from avbook.tags_overlay import TagOverrideSnapshot

from .filters import _tag_intersect_subquery, assemble_where, build_where

logger = logging.getLogger(__name__)

# 列表 / 游标 / LTX 共用的影片列清单（单一事实来源，避免多处漂移）
_MOVIE_COLS = (
    "m.id, m.number, m.title, m.cover_url, m.thumb_url, m.release_date, "
    "m.score, m.duration, m.type, m.magnets_count, m.magnets_latest_at, "
    "m.has_cnsub, m.has_preview_images, "
    "m.has_preview_video, m.can_play, m.reviews_count, m.comments_count, "
    "m.want_watch_count, m.watched_count"
)


def count_movies(con, spec: FilterSpec, *, ov: TagOverrideSnapshot,
                 catalog: TagCatalog) -> "int | None":
    """按与 query_movies 相同的条件统计总条数；仅「尾页」请求时调用（正常翻页不 count）。
    失败返回 None。"""
    wc = build_where(con, spec, ov=ov, catalog=catalog)
    tag_groups = wc.tag_groups
    if any(not g for g in tag_groups):
        return 0
    actor_id = wc.meta.get("actor_id") or ""
    # count 需要遍历全部匹配行：用 +m.type 禁用 type 索引回表，让优化器选全表/覆盖扫描
    # （c10 等标量标志位条件下比走 type 索引逐行回表快约 10 倍）
    clauses_c = list(wc.clauses)
    if clauses_c and clauses_c[0] == "m.type = ?":
        clauses_c[0] = "+m.type = ?"
    base_where_c = ("WHERE " + " AND ".join(clauses_c)) if clauses_c else ""
    sql_where, sql_params = assemble_where(clauses_c, wc.params, tag_groups, ov)
    try:
        if actor_id:
            sql = (f"SELECT count(*) FROM movies m "
                   f"JOIN movie_actors ma ON ma.movie_id=m.id AND ma.actor_id=? {sql_where}")
            return int(con.execute(sql, [actor_id] + sql_params).fetchone()[0])
        if len(tag_groups) > 1:
            counts = catalog.tag_counts()
            group_counts = [sum(counts.get(tid, 0) for tid in g) for g in tag_groups]
            if min(group_counts) < _MULTI_TAG_SELECTIVE_MAX:
                sub, tag_params = _tag_intersect_subquery(tag_groups, ov)
                sql = (f"SELECT count(*) FROM movies m "
                       f"JOIN ({sub}) x ON x.movie_id=m.id {base_where_c}")
                return int(con.execute(sql, tag_params + list(wc.params)).fetchone()[0])
        return int(con.execute(
            f"SELECT count(*) FROM movies m {sql_where}", sql_params).fetchone()[0])
    except sqlite3.Error as exc:
        logger.warning("影片计数查询失败: %s", exc)
        return None


def _count_cache_key(spec: FilterSpec, stamp, user_ver) -> str:
    return ("count:" + repr(stamp) + ":" + repr(user_ver) + ":"
            + json.dumps(spec.query_key(), sort_keys=True, ensure_ascii=False, default=str))


def count_movies_cached(cache, con, spec: FilterSpec, *, ov: TagOverrideSnapshot,
                        catalog: TagCatalog, stamp, user_ver, ttl: float = 120) -> "int | None":
    """count_movies 的短 TTL 缓存（「尾页」请求时统计，后续翻页自动复用）。"""
    key = _count_cache_key(spec, stamp, user_ver)
    return cache.get_or_load(key, lambda: count_movies(con, spec, ov=ov, catalog=catalog), ttl=ttl)


def count_movies_peek(cache, spec: FilterSpec, *, stamp, user_ver) -> "int | None":
    """只读已缓存的 count，不触发统计；未命中返回 None（普通翻页据此自动启用尾页优化）。"""
    return cache.get(_count_cache_key(spec, stamp, user_ver), None)


# --------------------------------------------------------------------------
# 游标（keyset）分页 token：排序键 + 边界值 + 影片 id + 方向 + 页码 + 筛选指纹
# --------------------------------------------------------------------------
def cursor_fingerprint(spec: FilterSpec) -> str:
    """筛选条件指纹（基于 FilterSpec.query_key）；筛选一变指纹即变，旧游标自动失效。"""
    raw = json.dumps(spec.query_key(), ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _resolve_order(spec: FilterSpec, sort_key: str) -> "tuple[str, str, list]":
    """解析排序键 → (实际 sort_key, ORDER BY 子句, 排序参数列表)。"""
    if sort_key == "relevance" and (spec.q or "").strip():
        qv = spec.q.strip()
        scope = spec.scope or "video"
        if scope == "number":
            order = ("CASE WHEN UPPER(m.number)=UPPER(?) THEN 0 "
                     "WHEN UPPER(m.number) LIKE UPPER(?) THEN 1 ELSE 2 END, m.release_date DESC")
            return "relevance", order, [qv, qv + "%"]
        if scope == "video":
            order = ("CASE WHEN UPPER(m.number)=UPPER(?) THEN 0 "
                     "WHEN UPPER(m.number) LIKE UPPER(?) THEN 1 "
                     "WHEN UPPER(m.number) LIKE UPPER(?) THEN 2 "
                     "WHEN m.title LIKE ? OR m.origin_title LIKE ? THEN 3 ELSE 4 END, "
                     "m.release_date DESC")
            return "relevance", order, [qv, qv + "%", "%" + qv + "%", "%" + qv + "%", "%" + qv + "%"]
        return "relevance", "m.release_date DESC", []
    if sort_key in SORTS:
        return sort_key, SORTS[sort_key].order_by, []
    return "date", SORTS["date"].order_by, []


def _fetch_scan(con, wc, tag_groups, ov, *, order: str, tie_sql: str, limit: int,
                offset: int, order_params: list) -> "tuple[list, bool]":
    """按日期/排序索引顺序扫描 + 每个标签组一个相关 EXISTS，LIMIT 提前终止。返回 (rows, interrupted)。"""
    actor_id = wc.meta.get("actor_id") or ""
    sql_where, sql_params = assemble_where(wc.clauses, wc.params, tag_groups, ov)
    from_sql = "FROM movies m"
    lead_params: list = []
    if actor_id:
        from_sql += " JOIN movie_actors ma ON ma.movie_id=m.id AND ma.actor_id=?"
        lead_params = [actor_id]
    sql = (f"SELECT {_MOVIE_COLS} {from_sql} {sql_where} "
           f"ORDER BY {order}, {tie_sql} LIMIT ? OFFSET ?")
    try:
        return [dict(r) for r in con.execute(
            sql, lead_params + sql_params + order_params + [limit, offset])], False
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e).lower():
            return [], True
        return [], False
    except sqlite3.Error as exc:
        logger.warning("列表扫描查询失败: %s", exc)
        return [], False


def _fetch_intersect(con, tag_groups, ov, where: str, params: list, *, order: str, tie_sql: str,
                     limit: int, offset: int, order_params: list) -> list:
    """标签交集优先：先算 movie_id 交集再回表排序，适合稀疏组合。"""
    sub, tag_params = _tag_intersect_subquery(tag_groups, ov)
    sql = (f"SELECT {_MOVIE_COLS} FROM movies m "
           f"JOIN ({sub}) x ON x.movie_id=m.id {where} "
           f"ORDER BY {order}, {tie_sql} LIMIT ? OFFSET ?")
    try:
        return [dict(r) for r in con.execute(
            sql, tag_params + params + order_params + [limit, offset])]
    except sqlite3.Error as exc:
        logger.warning("列表标签交集查询失败: %s", exc)
        return []


def _select_rows(con, wc, tag_groups, ov, catalog: TagCatalog, *, order: str, tie_sql: str,
                 limit: int, offset: int, order_params: list) -> list:
    """普通分页取数策略：单条件/演员走扫描；多标签组按选择度选交集或带预算早停的扫描。"""
    actor_id = wc.meta.get("actor_id") or ""
    if actor_id or not tag_groups or len(tag_groups) == 1:
        rows, _ = _fetch_scan(con, wc, tag_groups, ov, order=order, tie_sql=tie_sql,
                              limit=limit, offset=offset, order_params=order_params)
        return rows
    counts = catalog.tag_counts()
    group_counts = [sum(counts.get(tid, 0) for tid in g) for g in tag_groups]
    if min(group_counts) < _MULTI_TAG_SELECTIVE_MAX:
        return _fetch_intersect(con, tag_groups, ov, wc.where_sql, list(wc.params),
                                order=order, tie_sql=tie_sql, limit=limit, offset=offset,
                                order_params=order_params)
    deadline = time.monotonic() + _MULTI_TAG_BUDGET_SEC
    con.set_progress_handler(
        lambda: 1 if time.monotonic() > deadline else 0,
        _MULTI_TAG_PROGRESS_STEPS)
    try:
        rows, interrupted = _fetch_scan(con, wc, tag_groups, ov, order=order, tie_sql=tie_sql,
                                        limit=limit, offset=offset, order_params=order_params)
    finally:
        con.set_progress_handler(None, 0)
    if interrupted:
        return _fetch_intersect(con, tag_groups, ov, wc.where_sql, list(wc.params),
                                order=order, tie_sql=tie_sql, limit=limit, offset=offset,
                                order_params=order_params)
    return rows


def _query_cursor_page(con, wc, tag_groups, ov, *, cursor: dict, per_page: int, page: int,
                       total, meta: dict, sort_key: str, order_params: list) -> dict:
    """游标 keyset 分页：按排序键边界值走索引范围 seek，拆成「同值 + 更值 + NULL 段」三段查询。"""
    actor_id = wc.meta.get("actor_id") or ""
    sort_spec = SORTS[sort_key]
    col = sort_spec.column
    val = cursor.get("v")
    mid = str(cursor.get("i") or "")
    cursor_dir = cursor.get("d")
    base_from = "FROM movies m"
    base_lead: list = []
    if actor_id:
        base_from += " JOIN movie_actors ma ON ma.movie_id=m.id AND ma.actor_id=?"
        base_lead = [actor_id]
    lim = per_page + 1

    def _ks(cond: str, cond_params: list, order_sql: str, tie: str, k: int) -> list:
        """单段 keyset 查询。"""
        extra_clauses = list(wc.clauses) + ([cond] if cond else [])
        sw, sp = assemble_where(extra_clauses, list(wc.params) + list(cond_params), tag_groups, ov)
        sql = (f"SELECT {_MOVIE_COLS} {base_from} {sw} "
               f"ORDER BY {order_sql}, {tie} LIMIT ?")
        try:
            return [dict(r) for r in con.execute(sql, base_lead + sp + order_params + [k])]
        except sqlite3.Error as exc:
            logger.warning("游标分页子查询失败: %s", exc)
            return []

    rows: list = []
    if cursor_dir == "next":
        fwd_order = sort_spec.order_by
        if val is None:
            rows = _ks(f"({col} IS NULL AND m.id > ?)", [mid], fwd_order, "m.id", lim)
        else:
            rows = _ks(f"({col} = ? AND m.id > ?)", [val, mid], fwd_order, "m.id", lim)
            if len(rows) < lim:
                rows.extend(_ks(f"({col} < ?)", [val], fwd_order, "m.id", lim - len(rows)))
            if len(rows) < lim:
                rows.extend(_ks(f"({col} IS NULL)", [], fwd_order, "m.id", lim - len(rows)))
        items = rows[:per_page]
        has_next = len(rows) > per_page
        has_prev = page > 1
    else:
        rev_order = sort_spec.asc_order
        if val is None:
            rows = _ks(f"({col} IS NULL AND m.id < ?)", [mid], rev_order, "m.id DESC", lim)
            if len(rows) < lim:
                rows.extend(_ks(f"({col} IS NOT NULL)", [], rev_order, "m.id DESC", lim - len(rows)))
        else:
            rows = _ks(f"({col} = ? AND m.id < ?)", [val, mid], rev_order, "m.id DESC", lim)
            if len(rows) < lim:
                rows.extend(_ks(f"({col} > ?)", [val], rev_order, "m.id DESC", lim - len(rows)))
        more_prev = len(rows) > per_page
        items = list(reversed(rows[:per_page]))
        has_prev = more_prev
        has_next = bool(items)
    return {
        "items": items, "page": page, "has_next": has_next, "has_prev": has_prev,
        "total": total, "meta": meta, "sort": sort_key,
    }


def query_movies(con, spec: FilterSpec, *, ov: TagOverrideSnapshot, catalog: TagCatalog,
                 page: int = 1, per_page: "int | None" = None,
                 known_total: "int | None" = None, tail: bool = False,
                 cursor: "dict | None" = None) -> dict:
    """列表查询。返回 {items, page, has_next, has_prev, total, meta, sort}。"""
    page = max(1, int(page or 1))
    if per_page is None:
        per_page = DEFAULT_PER_PAGE
    sort_key, order, order_params = _resolve_order(spec, spec.sort or "date")
    wc = build_where(con, spec, ov=ov, catalog=catalog)
    tag_groups = wc.tag_groups
    where = wc.where_sql
    params = list(wc.params)
    meta = wc.meta

    # 标签名无法解析到任何 tag_id → 必然无结果，直接短路
    if any(not g for g in tag_groups):
        return {"items": [], "page": page, "has_next": False, "has_prev": page > 1,
                "total": None, "meta": meta, "sort": sort_key}

    use_cursor = (cursor is not None and bool(cursor) and sort_key in SORTS
                  and cursor.get("s") == sort_key)

    # 总条数只在「无筛选/仅类型」形态下快速计算
    total = known_total
    simple = spec.can_fast_count and not tag_groups
    if simple and total is None and not use_cursor:
        try:
            total = con.execute(f"SELECT count(*) FROM movies m {where}", params).fetchone()[0]
        except sqlite3.Error as exc:
            logger.warning("列表简单计数失败: %s", exc)
            total = None

    if use_cursor and cursor is not None:
        return _query_cursor_page(con, wc, tag_groups, ov, cursor=cursor, per_page=per_page,
                                  page=page, total=total, meta=meta, sort_key=sort_key,
                                  order_params=order_params)

    offset = (page - 1) * per_page
    limit = per_page + 1
    tail_rows = 0
    tail_has_next = False
    tie_sql = "m.id"
    if tail and known_total is not None and sort_key in SORTS:
        # 从排序末尾反向取数：反向 OFFSET 更小时走反向 LIMIT，避免大 OFFSET 扫描
        if offset >= known_total:
            return {"items": [], "page": page, "has_next": False, "has_prev": page > 1,
                    "total": known_total, "meta": meta, "sort": sort_key}
        rev_offset = max(0, known_total - offset - per_page)
        if rev_offset < offset and rev_offset <= per_page * 10:
            tail_rows = min(per_page, known_total - offset)
            tail_has_next = offset + per_page < known_total
            limit = tail_rows
            offset = rev_offset
            order = SORTS[sort_key].reversed_order
            tie_sql = "m.id DESC"

    rows = _select_rows(con, wc, tag_groups, ov, catalog, order=order, tie_sql=tie_sql,
                        limit=limit, offset=offset, order_params=order_params)
    if tail_rows:
        rows = list(reversed(rows))
        has_next = tail_has_next
        items = rows[:per_page]
        has_prev = page > 1
    else:
        has_next = len(rows) > per_page
        items = rows[:per_page]
        has_prev = page > 1
    return {
        "items": items, "page": page, "has_next": has_next, "has_prev": has_prev,
        "total": total, "meta": meta, "sort": sort_key,
    }


def norm_ltx_since(value) -> str:
    """规范化 /ltx 的 since 日期参数（YYYY-MM-DD）；空或非法时回退默认 LTX_MAGNET_SINCE。"""
    s = str(value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        try:
            time.strptime(s, "%Y-%m-%d")
            return s
        except ValueError:
            pass
    return LTX_MAGNET_SINCE


def _ltx_like_pattern() -> str:
    """LTX 关键词的 LIKE 模式（转义通配符；默认 LIKE 对 ASCII 大小写不敏感，可同时命中 ltx/LTX）。"""
    kw = (LTX_MAGNET_KEYWORD.replace("\\", "\\\\")
          .replace("%", "\\%").replace("_", "\\_"))
    return f"%{kw}%"


def _ltx_exclude_sql(catalog: TagCatalog, ov: TagOverrideSnapshot) -> "tuple[str, list]":
    """排除「有效标签已含 LTX 标签」的条件 (SQL, params)（统一走 tag_id 与覆盖快照）。"""
    ltx_tids = catalog.tag_ids_named(LTX_TAG_NAME)
    if not ltx_tids:
        return "AND 1=1", []
    cond, params = tags_overlay.tag_exclude_sql(ltx_tids, ov)
    return f"AND {cond}", params


def _ltx_magnet_movies_sql() -> str:
    """LTX 候选磁力所属影片的 ID 子查询（从 magnets 驱动，参数顺序：since, like 模式）。

    写成外层 `EXISTS (SELECT 1 FROM magnets g WHERE g.movie_id=m.id AND ...)` 时，SQLite 会沿
    idx_movies_date 按日期倒序逐行探测 magnets 主键（106 万行全扫，实测 ~7s）；从 magnets
    按 created_at 筛出磁力行再取 DISTINCT movie_id，结果一致且实测 ~0.3s。
    """
    return ("SELECT DISTINCT movie_id FROM magnets WHERE created_at > ? "
            "AND name LIKE ? ESCAPE '\\'")


def ltx_candidate_ids(con, catalog: TagCatalog, ov: TagOverrideSnapshot,
                      since: "str | None" = None) -> "list[tuple[str, int]]":
    """满足 /ltx 筛选条件的全部影片 (id, type)（不分页，按发布日期倒序）。

    条件与 query_ltx_candidates 完全一致：存在 created_at > since 且 name 含 LTX 的磁力，
    且影片当前标签不含 LTX_TAG_NAME（任意 type）。
    """
    since_s = norm_ltx_since(since)
    ltx_cond, ltx_params = _ltx_exclude_sql(catalog, ov)
    sql = (
        f"SELECT m.id, m.type FROM ({_ltx_magnet_movies_sql()}) g "
        "JOIN movies m ON m.id = g.movie_id WHERE 1=1 " +
        ltx_cond + " ORDER BY m.release_date DESC, m.id"
    )
    rows = con.execute(sql, [since_s, _ltx_like_pattern()] + ltx_params).fetchall()
    return [(str(r[0]), int(r[1]) if r[1] is not None else 0) for r in rows]


def query_ltx_candidates(con, catalog: TagCatalog, ov: TagOverrideSnapshot, page: int = 1,
                         per_page: int = DEFAULT_PER_PAGE, since: "str | None" = None) -> dict:
    """LTX 磁力候选影片列表（按发布日期倒序）；返回结构同 query_movies（total 不统计）。

    since：磁力建立日期下限（严格大于，YYYY-MM-DD），默认 LTX_MAGNET_SINCE。
    """
    page = max(1, int(page or 1))
    since_s = norm_ltx_since(since)
    offset = (page - 1) * per_page
    limit = per_page + 1
    ltx_cond, ltx_params = _ltx_exclude_sql(catalog, ov)
    sql = (
        f"SELECT {_MOVIE_COLS} FROM ({_ltx_magnet_movies_sql()}) g "
        "JOIN movies m ON m.id = g.movie_id WHERE 1=1 " +
        ltx_cond + " ORDER BY m.release_date DESC, m.id LIMIT ? OFFSET ?"
    )
    params = [since_s, _ltx_like_pattern()] + ltx_params
    try:
        rows = [dict(r) for r in con.execute(sql, params + [limit, offset])]
    except sqlite3.Error as exc:
        logger.warning("LTX 候选查询失败: %s", exc)
        rows = []
    has_next = len(rows) > per_page
    return {
        "items": rows[:per_page], "page": page, "has_next": has_next,
        "has_prev": page > 1, "total": None, "meta": {}, "sort": "date",
        "since": since_s,
    }


def type_counts(con, cache, stamp) -> "dict[int, int]":
    def _load():
        out = {}
        for t in range(5):
            try:
                out[t] = con.execute("SELECT count(*) FROM movies WHERE type=?", (t,)).fetchone()[0]
            except sqlite3.Error as exc:
                logger.warning("类别影片计数失败 type=%s: %s", t, exc)
                out[t] = 0
        return out
    return dict(cache.get_or_load(f"type_counts:{stamp}", _load, ttl=120))


def years_for_type(con, mtype: int, cache, stamp) -> "list[tuple[str, int]]":
    def _load():
        try:
            rows = con.execute(
                "SELECT substr(release_date,1,4) y, count(*) c FROM movies "
                "WHERE type=? AND release_date >= '2000' AND release_date < '2030' "
                "GROUP BY y ORDER BY y DESC", (mtype,)).fetchall()
            return [(r[0], r[1]) for r in rows if r[0]]
        except sqlite3.Error as exc:
            logger.warning("年份统计查询失败 type=%s: %s", mtype, exc)
            return []
    return list(cache.get_or_load(f"years:{stamp}:{mtype}", _load, ttl=600))
