#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""avbook.filtering —— 筛选条件唯一不可变模型 FilterSpec 与游标编码。

设计约束：
  - 纯模型模块：不 import sqlite3 / db / 视图层，不在解析过程中直接查询数据库；
  - 标签解析（原始名/面板值 -> tag_id）通过传入的 tag_resolver 完成；
  - 基本筛选（c10）内部只保存语义 key（basic_keys，如 "magnets"/"single"），不以中文 label 作依据；
  - URL/Query/Cookie 双向编解码集中在 filter_url.py；视图与 SQL 查询统一消费 FilterSpec。
"""
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

from avbook import taxonomy

TYPE_KIND = {0: "", 1: "uncensored", 2: "western", 3: "fc2", 4: "anime"}
KIND_TYPE = {"": 0, "uncensored": 1, "western": 2, "fc2": 3, "anime": 4}
C_TAG_PARAMS = ("c0", "c1", "c2", "c3", "c4", "c5", "c6", "c7")


@dataclass(frozen=True)
class SortSpec:
    """结构化排序定义（列名 + 方向），避免字符串 rsplit / replace 拼接。"""

    label: str
    column: str
    direction: str = "DESC"

    @property
    def order_by(self) -> str:
        return f"{self.column} {self.direction}"

    @property
    def reversed_order(self) -> str:
        rev = "ASC" if self.direction == "DESC" else "DESC"
        return f"{self.column} {rev}"

    @property
    def asc_order(self) -> str:
        return f"{self.column} ASC"


SORTS = {
    "date": SortSpec("日期（新→旧）", "m.release_date"),
    "magnets": SortSpec("磁力更新（新→旧）", "m.magnets_latest_at"),
    "score": SortSpec("评分（高→低）", "m.score"),
    "want": SortSpec("想看（多→少）", "m.want_watch_count"),
    "watched": SortSpec("看过（多→少）", "m.watched_count"),
    "reviews": SortSpec("评价数（多→少）", "m.reviews_count"),
    "duration": SortSpec("时长（长→短）", "m.duration"),
}
SORT_TYPES = {0: "date", 1: "score", 2: "reviews", 3: "want", 4: "watched"}
SORT_TYPE_OF = {v: k for k, v in SORT_TYPES.items()}
SCOPES = {
    "video": "影片",
    "number": "番号",
    "actor": "演员",
    "maker": "片商",
    "series": "系列",
    "director": "导演",
}
TAB_FILTER_KEYS = {"playable", "single", "download", "cnsub", "preview"}
ACTOR_T_FLAGS = {"p", "k", "s", "d", "l", "c"}

ENTITY_FILTERS = {"playable", "single", "download", "cnsub", "preview"}
SEARCH_F_TO_SCOPE = {"actor": "actor", "maker": "maker", "director": "director",
                     "series": "series", "code": "number"}
SEARCH_SCOPE_TO_F = {v: k for k, v in SEARCH_F_TO_SCOPE.items()}
LEGACY_BASIC = {"playable": "6", "cnsub_playable": "7", "magnets": "1", "cnsub": "2",
                "preview_images": "3", "preview_video": "5"}
LEGACY_DUR = {"lt45": "lt-45", "45_90": "45-90", "90_120": "90-120", "gt120": "gt-120"}

BASIC_COOKIE = "javdb_basic"
BASIC_DEFAULT_FLAGS = ("1",)
LM_COOKIE = "javdb_lm"


def cookie_value(header: str, name: str) -> "str | None":
    for part in (header or "").split(";"):
        k, sep, v = part.strip().partition("=")
        if sep and k.strip() == name:
            return v.strip()
    return None


def tags_base_for(mtype: "int | None") -> str:
    k = TYPE_KIND.get(mtype, "") if mtype is not None else ""
    return "/tags" + ("/" + k if k else "")


@dataclass(frozen=True)
class FilterSpec:
    """全站唯一筛选模型（不可变）。

    - mtype：int 0..4 表示按类别筛选；None 表示跨类别（type=all）。
    - base：规范页面路径（/tags、/tags/uncensored、/search、/actors/<id>、/makers/<id> 等）；
      直接构造时缺省为 ''，由 effective_base 按 mtype 推导对应 /tags 路径。
    - ex_tag_ids：排除标签的规范 tag_id 元组（URL 的 ex 默认输出 tag_id，解析端兼容旧版标签名并在入口解析一次，SQL 与页面胶囊显示共用同一组 id）。
    - c_params：c0..c7 -> 选中值元组，__post_init__ 内以 MappingProxyType 包装为只读映射。
    """

    mtype: "int | None" = None
    base: str = ""
    c_params: "Mapping[str, tuple[str, ...]]" = field(default_factory=dict)
    basic_keys: tuple[str, ...] = ()
    duration: str = ""
    year: str = ""
    tag: str = ""
    ex_tag_ids: tuple[str, ...] = ()
    q: str = ""
    scope: str = "video"
    f: str = ""
    t_values: tuple[str, ...] = ()
    sort: str = "date"
    sort_explicit: bool = False
    actor_id: str = ""
    director_id: str = ""
    maker_id: str = ""
    publisher_id: str = ""
    series_id: str = ""
    video_code: str = ""
    lm: str = "v"

    def __post_init__(self) -> None:
        frozen_c = {str(p): tuple(str(x) for x in vals if str(x))
                    for p, vals in (self.c_params or {}).items() if vals}
        object.__setattr__(self, "c_params", MappingProxyType(frozen_c))
        object.__setattr__(self, "basic_keys", tuple(self.basic_keys or ()))
        object.__setattr__(self, "ex_tag_ids", tuple(self.ex_tag_ids or ()))
        object.__setattr__(self, "t_values", tuple(self.t_values or ()))

    @property
    def effective_base(self) -> str:
        return self.base or tags_base_for(self.mtype)

    @property
    def kind(self) -> str:
        """只读派生属性：类别页面对应 kind（'' / uncensored / ...），跨类别或非类别页为 'all' 或类别键。"""
        if self.is_tags:
            return TYPE_KIND.get(self.mtype, "") if self.mtype is not None else ""
        return "all" if self.mtype is None else TYPE_KIND.get(self.mtype, "")

    @property
    def is_tags(self) -> bool:
        return not self.base or self.base.startswith("/tags")

    @property
    def is_search(self) -> bool:
        return self.base == "/search"

    @property
    def is_actor_page(self) -> bool:
        return self.base.startswith("/actors/")

    @property
    def tab_filter(self) -> str:
        """映射到 SQL tab 筛选的 f 值（搜索 scope 切换类 f 不进入 SQL tab 条件）。"""
        return self.f if (self.f in ENTITY_FILTERS or self.f == "list") else ""

    def basic_values(self) -> "list[str]":
        """将语义 basic_keys 映射回本类别 c10 URL 值（保持有序）。"""
        vals: list[str] = []
        if self.mtype is not None:
            for k in self.basic_keys:
                v = taxonomy.basic_value_for_key(self.mtype, k)
                if v is not None and v not in vals:
                    vals.append(v)
            vals.sort(key=lambda x: int(x) if x.isdigit() else 0)
        return vals

    def ex_names(self, tag_id_to_name: Mapping[str, str]) -> "tuple[str, ...]":
        """排除标签的显示名元组（按 tag_id 从词表映射）。"""
        return tuple(tag_id_to_name.get(tid, tid) for tid in self.ex_tag_ids)

    def query_key(self) -> tuple:
        """影响 SQL 查询语义的规范化键（供游标指纹与 count 缓存键使用；排除 lm/base 等展示参数）。"""
        c_sorted = tuple(sorted((p, tuple(vals)) for p, vals in self.c_params.items() if vals))
        scope = self.scope if self.q else "video"
        return (
            self.mtype, c_sorted, tuple(self.basic_keys), self.duration, self.year,
            self.tag, tuple(self.ex_tag_ids), self.q, scope, self.tab_filter,
            tuple(self.t_values), self.actor_id, self.director_id, self.maker_id,
            self.publisher_id, self.series_id, self.video_code, self.sort or "date",
        )

    @property
    def can_fast_count(self) -> bool:
        """是否属于「无筛选、可直接快速 count」的形态（与原 listing simple 条件一致）。"""
        return not (self.basic_keys or self.c_params or self.duration or self.year or self.tag
                    or self.ex_tag_ids or self.q or self.actor_id or self.director_id
                    or self.maker_id or self.publisher_id or self.series_id or self.video_code
                    or self.tab_filter or self.t_values)

    def to_url(self, page=None, base=None, drop=None, lm=None, tag_names=None, **changes) -> str:
        from avbook import filter_url
        return filter_url.build_url(self, page=page, base=base, drop=drop, lm=lm,
                                    tag_names=tag_names, **changes)


def _basic_values_to_keys(mtype: "int | None", values) -> tuple[str, ...]:
    if mtype is None:
        return ()
    keys: list[str] = []
    for v in values:
        k = taxonomy.basic_filter_key(mtype, v)
        if k and k not in keys:
            keys.append(k)
    return tuple(keys)


def parse_ex_names(raw_ex: str) -> "list[str]":
    """从已解码的 ex 字符串按逗号切分（原始查询串的切分请用 filter_url 的未解码切分）。"""
    return [x.strip() for x in str(raw_ex or "").split(",") if x.strip()]


def parse_filter_spec(args: dict, kind: "str | None" = None, base: "str | None" = None,
                      *, tag_resolver, cookie_header: "str | None" = None,
                      apply_cookie_defaults: bool = False,
                      raw_ex_names: "list[str] | None" = None) -> "tuple[FilterSpec, list[str]]":
    """把 URL 查询参数解析为不可变 FilterSpec，并返回需下发的 Set-Cookie 列表。

    tag_resolver：需提供 resolve_tag_id(t, name)、resolve_panel_value(t, p, v)、
                  panel_value_tag(t, v)、panel0_value_tag(v)、tag_id_to_name()。
    """
    args = args or {}
    if kind is None:
        t = args.get("type")
        if t is not None and str(t) != "" and str(t).lower() != "all":
            try:
                kind = TYPE_KIND.get(int(t), "")
            except (TypeError, ValueError):
                kind = ""
        else:
            kind = ""
    t_int = None if kind == "all" else KIND_TYPE.get(kind, 0)
    canon_base = base or tags_base_for(t_int)
    if base is not None and base.startswith("/actors/"):
        raw_type = str(args.get("type") or "").strip()
        if raw_type in ("0", "1", "2", "3", "4"):
            t_int = int(raw_type)
            kind = "all" if t_int is None else kind

    ok_params = taxonomy.panel_params(t_int) if t_int is not None else set()
    raw_c: dict = {}
    for p in C_TAG_PARAMS:
        raw = str(args.get(p) or "").strip()
        if raw and p in ok_params:
            vals = []
            for x in raw.split(","):
                x = x.strip()
                if x and x not in vals:
                    vals.append(x)
            if vals:
                raw_c[p] = tuple(vals)
    duration = (str(args.get("c9") or "").strip()) if t_int is not None else ""
    year = (str(args.get("c11") or "").strip()).strip("[]'\" ")
    if not (t_int is not None and re.fullmatch(r"(19|20)\d{2}", year)):
        year = ""
    basic_vals = sorted(
        {x.strip() for x in str(args.get("c10") or "").split(",")
         if x.strip() in (taxonomy.valid_flags(t_int) if t_int is not None else set())},
        key=lambda x: int(x))

    # 旧参数兼容归一（basic / duration / year -> 现参数）
    basic_legacy = args.get("basic") or ""
    ok_flags = taxonomy.valid_flags(t_int) if t_int is not None else set()
    if basic_legacy in LEGACY_BASIC and LEGACY_BASIC[basic_legacy] in ok_flags:
        lv = LEGACY_BASIC[basic_legacy]
        if lv not in basic_vals:
            basic_vals.append(lv)
            basic_vals.sort(key=int)
    dur_legacy = args.get("duration") or ""
    if not duration and t_int is not None and dur_legacy in LEGACY_DUR:
        duration = LEGACY_DUR[dur_legacy]
    year_legacy = (args.get("year") or "").strip()
    if not year and t_int is not None and re.fullmatch(r"(19|20)\d{2}", year_legacy):
        year = year_legacy

    tag_val = (str(args.get("tag") or "").strip() if t_int is not None else "")

    # 排除标签：解析为规范 tag_id 元组，并执行「排除优先」剔除冲突包含项（按 tag_id 精确比对）
    ex_tids: list[str] = []
    names_in = raw_ex_names if raw_ex_names is not None else parse_ex_names(
        str(args.get("ex") or "") if t_int is not None else "")
    if t_int is not None:
        for nm in names_in:
            nm = (nm or "").strip()
            if not nm:
                continue
            tid = tag_resolver.resolve_tag_id(t_int, nm)
            if tid and tid not in ex_tids:
                ex_tids.append(tid)
    if ex_tids:
        ex_set = set(ex_tids)
        for p in list(raw_c.keys()):
            kept = []
            for v in raw_c[p]:
                tid = tag_resolver.resolve_panel_value(t_int, p, v)
                if tid and tid in ex_set:
                    continue
                kept.append(v)
            if kept:
                raw_c[p] = tuple(kept)
            else:
                raw_c.pop(p, None)
        if tag_val and tag_resolver.resolve_tag_id(t_int, tag_val) in ex_set:
            tag_val = ""

    scope = (str(args.get("scope") or "video") or "video").strip() or "video"
    if scope not in SCOPES:
        scope = "video"
    raw_f = (str(args.get("f") or "")).strip().lower()
    f = ""
    if base is not None:
        if base == "/search":
            if raw_f in SEARCH_F_TO_SCOPE:
                scope = SEARCH_F_TO_SCOPE[raw_f]
                f = raw_f
            elif raw_f in ENTITY_FILTERS or raw_f == "list":
                f = raw_f
            else:
                f = SEARCH_SCOPE_TO_F.get(scope, "")
        else:
            f = raw_f if raw_f in ENTITY_FILTERS else ""

    t_values: list[str] = []
    if base is not None and base.startswith("/actors/"):
        for tv in str(args.get("t") or "").split(","):
            tv = tv.strip()
            if not tv or tv in t_values:
                continue
            ok = tv in ACTOR_T_FLAGS
            if not ok and t_int is not None:
                ok = bool(tag_resolver.panel_value_tag(t_int, tv))
            elif not ok:
                ok = bool(tag_resolver.panel0_value_tag(tv))
            if ok:
                t_values.append(tv)

    sort_key = "date"
    sort_explicit = False
    st_raw = str(args.get("sort_type") or "").strip()
    if st_raw != "":
        try:
            st_int = int(st_raw)
        except ValueError:
            st_int = None
        if st_int in SORT_TYPES:
            sort_key = SORT_TYPES[st_int]
            sort_explicit = True
    raw_sort = (str(args.get("sort") or "")).strip()
    if not sort_explicit and raw_sort and (raw_sort in SORTS or raw_sort == "relevance"):
        sort_key = raw_sort
        sort_explicit = True
    if not sort_explicit and str(args.get("sb") or "").strip() == "1":
        sort_key = "date"
        sort_explicit = True

    cookies_out: list[str] = []
    lm = "h" if str(args.get("lm") or "").strip().lower() == "h" else "v"
    if apply_cookie_defaults:
        if base is None:
            explicit_c10 = ("c10" in args) or ("basic" in args)
            if explicit_c10:
                cookies_out.append(
                    f"{BASIC_COOKIE}={','.join(basic_vals)}; Path=/; Max-Age=31536000; SameSite=Lax")
            else:
                raw_cookie = cookie_value(cookie_header or "", BASIC_COOKIE)
                if raw_cookie is None:
                    basic_vals = [x for x in BASIC_DEFAULT_FLAGS
                                  if x in taxonomy.valid_flags(t_int)]
                else:
                    basic_vals = sorted(
                        {x.strip() for x in raw_cookie.split(",") if x.strip() in ok_flags},
                        key=int)
        raw_lm = str(args.get("lm") or "").strip().lower()
        if raw_lm in ("h", "v"):
            lm = raw_lm
            cookies_out.append(f"{LM_COOKIE}={raw_lm}; Path=/; Max-Age=31536000; SameSite=Lax")
        else:
            ck_lm = str(cookie_value(cookie_header or "", LM_COOKIE) or "").strip().lower()
            lm = "h" if ck_lm == "h" else "v"

    spec = FilterSpec(
        mtype=t_int,
        base=canon_base,
        c_params=raw_c,
        basic_keys=_basic_values_to_keys(t_int, basic_vals),
        duration=duration,
        year=year,
        tag=tag_val,
        ex_tag_ids=tuple(ex_tids),
        q=str(args.get("q") or "").strip(),
        scope=scope,
        f=f,
        t_values=tuple(t_values),
        sort=sort_key,
        sort_explicit=sort_explicit,
        actor_id=str(args.get("actor_id") or ""),
        director_id=str(args.get("director_id") or ""),
        maker_id=str(args.get("maker_id") or ""),
        publisher_id=str(args.get("publisher_id") or ""),
        series_id=str(args.get("series_id") or ""),
        video_code=str(args.get("video_code") or ""),
        lm=lm,
    )
    return spec, cookies_out


def encode_cursor(sort_key: str, value, movie_id, direction: str, page: int,
                  fp: str) -> str:
    """编码游标 token（urlsafe base64 无 padding）。direction: next / prev。"""
    payload = {"s": sort_key, "v": value, "i": str(movie_id), "d": direction,
               "p": int(page), "f": fp}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                     default=str).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(token) -> "dict | None":
    """解码游标 token；非法 / 缺字段返回 None。"""
    s = str(token or "").strip()
    if not s or len(s) > 512:
        return None
    try:
        pad = "=" * (-len(s) % 4)
        data = json.loads(base64.urlsafe_b64decode((s + pad).encode("ascii")).decode("utf-8"))
    except (ValueError, TypeError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    direction = data.get("d")
    sort_key = data.get("s")
    movie_id = data.get("i")
    try:
        page = int(data.get("p") or 0)
    except (TypeError, ValueError):
        return None
    fp = data.get("f")
    if direction not in ("next", "prev") or sort_key not in SORTS:
        return None
    if not movie_id or page < 1 or not isinstance(fp, str) or not fp:
        return None
    if "v" not in data:
        return None
    return {"s": sort_key, "v": data.get("v"), "i": str(movie_id), "d": direction,
            "p": page, "f": fp}
