"""
筛选条件 SQL 拼装（WhereClause / build_where）与有效标签子查询。

所有查询函数显式接收 `con`、覆盖快照 `ov` 与词表 `catalog`，不读取任何全局上下文。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from avbook import tags_overlay, taxonomy
from avbook.constants import (
    ACTOR_T_FLAGS, BASIC_FILTER_CONCEPTS, BASIC_FILTER_SQL, DURATIONS, LTX_CONCEPT_ID, TAB_FILTERS,
)
from avbook.filtering import C_TAG_PARAMS, FilterSpec
from avbook.tagcatalog import TagCatalog
from avbook.tags_overlay import TagOverrideSnapshot


@dataclass
class WhereClause:
    """SQL WHERE 条件组装器：内部只保存无前缀的 clause 列表，外层统一拼 WHERE。"""

    clauses: list[str] = field(default_factory=list)
    params: list = field(default_factory=list)
    tag_groups: list[list[str]] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    @property
    def sql(self) -> str:
        """不含 'WHERE ' 前缀的条件拼接串（无条件时为 ''）。"""
        return " AND ".join(c for c in self.clauses if c)

    @property
    def where_sql(self) -> str:
        s = self.sql
        return f"WHERE {s}" if s else ""


def assemble_where(clauses: list[str], params: list, tag_groups: list,
                   ov: TagOverrideSnapshot) -> "tuple[str, list]":
    """把基础 clauses 与各标签组 EXISTS 条件合并为 (带 WHERE 的完整子句, 参数列表)。"""
    all_clauses = [c for c in clauses if c]
    all_params = list(params)
    for ids in tag_groups:
        if not ids:
            all_clauses.append("0")
            continue
        cond, cond_params = tags_overlay.tag_include_sql(ids, ov)
        all_clauses.append(cond)
        all_params.extend(cond_params)
    body = " AND ".join(all_clauses)
    return (f"WHERE {body}" if body else ""), all_params


def video_code_where(eid: str, alias: str = "m") -> "tuple[str, list]":
    """番号前缀匹配的 WHERE 条件与参数（索引友好，供 /video_codes/<code> 与收藏番号计数共用）。

    语义：number_letter=eid、number 以 `eid-` 开头、number=eid 三者取或。
    写法避免对列套 UPPER()（否则无法使用 idx_movies_number_letter_nc / idx_movies_number_nc，
    106 万行全表扫描约 0.6~0.8s）；LIKE 默认 ASCII 不区分大小写，ESCAPE 转义 eid 中的 _ % \\。
    """
    code = (eid or "").strip()
    esc = code.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    sql = (f"({alias}.number_letter = ? COLLATE NOCASE "
           f"OR {alias}.number LIKE ? ESCAPE '\\' "
           f"OR {alias}.number = ? COLLATE NOCASE)")
    return sql, [code, esc + "-%", code]


def build_where(con, spec: FilterSpec, *, ov: TagOverrideSnapshot,
                catalog: TagCatalog) -> WhereClause:
    """根据 FilterSpec 构造 WhereClause（标签组条件放 tag_groups 由查询路径拼装）。

    排除标签为 spec.ex_tag_ids（规范 tag_id 元组），SQL 与 URL 不再重复解析名字。
    """
    tg: list[list[str]] = []
    wc = WhereClause(tag_groups=tg, meta={
        "actors": [], "tag_groups": tg, "exclude_groups": [], "exclude_ids": [], "actor_id": "",
    })
    clauses = wc.clauses
    params = wc.params
    tag_groups = wc.tag_groups
    meta = wc.meta

    def add_tag_ids(ids) -> None:
        clean: list = []
        for x in ids or ():
            x = str(x or "")
            if x and x not in clean:
                clean.append(x)
        if not clean:
            if [] not in tag_groups:
                tag_groups.append([])
            return
        fs = frozenset(clean)
        for g in tag_groups:
            if g and frozenset(g) == fs:
                return
        tag_groups.append(clean)

    mtype_int = None
    if spec.mtype is not None:
        try:
            mtype_int = int(spec.mtype)
            clauses.append("m.type = ?")
            params.append(mtype_int)
        except (TypeError, ValueError):
            mtype_int = None

    def concept_ids(concept) -> list:
        if mtype_int is not None:
            return catalog.concept_tag_ids_for_type(concept, mtype_int)
        return catalog.concept_tag_ids(concept)

    # 目标站筛选 tab（统一由 spec.tab_filter 提供，搜索 scope 切换 f 不在其中）
    tab = spec.tab_filter
    if tab == "list":
        clauses.append("0")
    elif tab == "single":
        add_tag_ids(concept_ids("单体作品"))
    elif tab in TAB_FILTERS:
        sql = TAB_FILTERS[tab][1]
        if sql:
            clauses.append(f"({sql})")

    # 演员页分类筛选 t_values（基础筛选 p/k/s/d/l/c 或当前类别面板值，组间 AND）
    for tv in spec.t_values:
        tv = str(tv or "").strip()
        if not tv:
            continue
        if tv in ACTOR_T_FLAGS:
            if tv == "k":
                add_tag_ids(concept_ids(LTX_CONCEPT_ID))
            elif tv == "s":
                add_tag_ids(concept_ids("单体作品"))
            elif tv == "l":
                clauses.append("(m.magnets_count>0)")
                add_tag_ids(concept_ids(LTX_CONCEPT_ID))
            else:
                clauses.append(f"({ACTOR_T_FLAGS[tv][1]})")
        else:
            tid = ((catalog.panel_value_tag(mtype_int, tv) if mtype_int is not None else None)
                   or catalog.panel0_value_tag(tv))
            if tid:
                add_tag_ids([tid])

    # 基本筛选 c10 的语义 key（FilterSpec.basic_keys 已是语义 key）
    if mtype_int is not None:
        for bkey in spec.basic_keys:
            concept_id = BASIC_FILTER_CONCEPTS.get(bkey)
            if concept_id:
                add_tag_ids(concept_ids(concept_id))
                continue
            sql_expr = BASIC_FILTER_SQL.get(bkey)
            if sql_expr:
                clauses.append(f"({sql_expr})")

        year = (spec.year or "").strip()
        if re.fullmatch(r"(19|20)\d{2}", year):
            clauses.append("m.release_date >= ? AND m.release_date <= ?")
            params.extend([f"{year}-01-01", f"{year}-12-31"])

        if spec.duration:
            dkey = taxonomy.DURATION_MAP.get(spec.duration)
            if dkey in DURATIONS:
                clauses.append(f"({DURATIONS[dkey][1]})")

        for cp in C_TAG_PARAMS:
            vals = spec.c_params.get(cp) or ()
            for val in vals:
                val = str(val).strip()
                if not val:
                    continue
                tid = (catalog.resolve_panel_value(mtype_int, cp, val)
                       or catalog.resolve_tag_id(mtype_int, val))
                add_tag_ids([tid] if tid else [])

        tag = (spec.tag or "").strip()
        if tag:
            tid = catalog.resolve_tag_id(mtype_int, tag)
            add_tag_ids([tid] if tid else [])

        exclude_groups = meta["exclude_groups"]
        for tid in spec.ex_tag_ids:
            tid = str(tid or "").strip()
            if not tid:
                continue
            if any(tid in g for g in exclude_groups):
                continue
            exclude_groups.append([tid])
            meta["exclude_ids"].append(tid)

    actor_id = (spec.actor_id or "").strip()
    if actor_id:
        meta["actor_id"] = actor_id

    director_id = (spec.director_id or "").strip()
    if director_id:
        clauses.append("m.director_id=?")
        params.append(director_id)
    maker_id = (spec.maker_id or "").strip()
    if maker_id:
        clauses.append("m.maker_id=?")
        params.append(maker_id)
    publisher_id = (spec.publisher_id or "").strip()
    if publisher_id:
        clauses.append("m.publisher_id=?")
        params.append(publisher_id)
    series_id = (spec.series_id or "").strip()
    if series_id:
        clauses.append("m.series_id=?")
        params.append(series_id)
    video_code = (spec.video_code or "").strip()
    if video_code:
        cond, cparams = video_code_where(video_code)
        clauses.append(cond)
        params.extend(cparams)

    q = (spec.q or "").strip()
    scope = spec.scope or "video"
    if q:
        like = f"%{q}%"
        prefix = f"{q}%"
        if scope == "number":
            clauses.append("m.number LIKE ? COLLATE NOCASE")
            params.append(prefix)
        elif scope == "actor":
            actors = [dict(r) for r in con.execute(
                "SELECT actor_id,name,gender,avatar_url FROM actors WHERE name LIKE ? ORDER BY name LIMIT 60",
                (like,))]
            meta["actors"] = actors
            ids = [a["actor_id"] for a in actors]
            if ids:
                # 写成 IN (子查询) 而非相关 EXISTS：SQLite 会先从 movie_actors(actor_id) 覆盖索引
                # 取出候选 movie_id，再按 movies 主键回表排序；相关 EXISTS 则会沿 idx_movies_type_date
                # 按日期扫全表逐行探测（命中演员很少时 60 万行全扫，实测 ~5s vs ~0.03s）。
                ph = ",".join("?" * len(ids))
                clauses.append(
                    f"m.id IN (SELECT movie_id FROM movie_actors WHERE actor_id IN ({ph}))")
                params.extend(ids)
            else:
                clauses.append("0")
        elif scope in ("maker", "series", "director"):
            col = {"maker": "maker_id", "series": "series_id",
                   "director": "director_id"}[scope]
            clauses.append(
                "m." + col + " IN (SELECT entity_id FROM entities WHERE kind=? AND name LIKE ?)")
            params.extend([scope, like])
        else:
            clauses.append("(m.number LIKE ? COLLATE NOCASE OR m.title LIKE ? OR m.origin_title LIKE ?)")
            params.extend([like, like, like])
    if meta["exclude_ids"]:
        ex_sql, ex_params = tags_overlay.tag_exclude_sql(meta["exclude_ids"], ov)
        clauses.append(ex_sql)
        params.extend(ex_params)
    return wc


def _tag_intersect_subquery(tag_groups, ov: TagOverrideSnapshot) -> "tuple[str, list]":
    """多个有效标签组（组内 OR、组间 AND）→ movie_id 交集子查询与参数（统一 tags_overlay 生成）。"""
    return tags_overlay.tag_intersect_subquery(tag_groups, ov)
