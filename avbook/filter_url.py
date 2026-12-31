"""filter_url.py —— FilterSpec 与 URL Query / Cookie 的双向编解码，以及列表路由解析。

所有列表 URL 生成与解析集中在此模块，消除多套字典状态与筛选模型之间的重复翻译。
"""
from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass, replace

from avbook.filtering import (
    C_TAG_PARAMS, ENTITY_FILTERS, SEARCH_F_TO_SCOPE, SORT_TYPE_OF, FilterSpec,
    parse_filter_spec,
)

# 实体页路由：路径段 → (实体类型, FilterSpec 字段名, 标题前缀)
ENTITY_ROUTES = {
    "directors": ("director", "director_id", "导演"),
    "makers": ("maker", "maker_id", "片商"),
    "publishers": ("publisher", "publisher_id", "发行商"),
    "series": ("series", "series_id", "系列"),
    "video_codes": ("video_code", "video_code", "番号"),
}
ENTITY_ROUTE_RE = re.compile(r"^/(%s)/(.*)$" % "|".join(ENTITY_ROUTES))
TAG_KINDS = ("uncensored", "western", "fc2", "anime")
ACTOR_TYPES = ("0", "1", "2", "3", "4")
# 标签列表页（/、/tags、/tags/<kind>）允许进入 FilterSpec 的查询参数白名单；
# 演员页 / 实体页分别由 for_actor_args / for_entity_args 白名单。
TAGS_FILTER_ARGS = (
    "type", "c0", "c1", "c2", "c3", "c4", "c5", "c6", "c7", "c9", "c10", "c11",
    "tag", "ex", "sort", "sort_type", "sb", "basic", "duration", "year", "lm", "page",
)


@dataclass(frozen=True)
class ListRoute:
    """列表页路由解析结果（强类型单一模型，直接承载 FilterSpec）。"""

    matched: bool
    redirect: str = ""
    reason: str = ""
    path: str = ""
    spec: "FilterSpec | None" = None
    page: int = 1
    set_cookies: tuple[str, ...] = ()
    actor_id: str = ""
    entity_kind: str = ""
    entity_param: str = ""
    entity_label: str = ""
    eid: str = ""
    route: str = ""
    search: bool = False


def actor_type_arg(args: dict, aid: str, actor_primary_type_fn) -> str:
    raw = str(args.get("type") or "").strip()
    if raw in ACTOR_TYPES:
        return raw
    return str(actor_primary_type_fn(aid))


def raw_ex_items(raw_query: str) -> "list[str] | None":
    """在未解码的 query string 上按分隔逗号切分 ex 再逐段 unquote，保证标签名内的英文逗号（%2C）不碎裂。"""
    if not raw_query:
        return None
    found = None
    for seg in raw_query.split("&"):
        k, sep, v = seg.partition("=")
        if sep and urllib.parse.unquote_plus(k) == "ex":
            found = v
    if found is None:
        return None
    return [urllib.parse.unquote_plus(p).strip() for p in found.split(",") if p.strip()]


def for_actor_args(args: dict, aid: str, a_type: str) -> dict:
    """演员页显式白名单参数（消除路由层手挑 7 个 key）。"""
    return {
        "type": a_type, "actor_id": aid,
        "sort": args.get("sort", ""), "sort_type": args.get("sort_type", ""),
        "f": args.get("f", ""), "t": args.get("t", ""), "ex": args.get("ex", ""),
        "lm": args.get("lm"), "page": args.get("page"),
    }


def for_entity_args(args: dict, param: str, raw_eid: str) -> dict:
    """实体页显式白名单参数。"""
    return {
        "type": "all", param: raw_eid,
        "sort": args.get("sort", ""), "sort_type": args.get("sort_type", ""),
        "f": args.get("f", ""), "ex": args.get("ex", ""), "lm": args.get("lm"),
        "page": args.get("page"),
    }


def for_tags_args(args: dict) -> dict:
    """标签列表页显式白名单参数（避免 maker_id / q / scope 等其它页面参数被误当作筛选条件）。"""
    return {k: args[k] for k in TAGS_FILTER_ARGS if k in args}


def parse_query(path: str, args: dict, *, tag_resolver, actor_primary_type_fn,
                cookie_header: "str | None" = None, apply_cookie_defaults: bool = True,
                raw_query: str = "") -> ListRoute:
    """解析列表类请求 URL → ListRoute（含 FilterSpec、页码、Cookie、实体/演员元信息）。"""
    path = path or "/"
    args = args or {}
    kind = None
    base = None
    search = False
    filter_args = dict(args)
    meta_extra: dict = {}
    raw_ex_names = raw_ex_items(raw_query)
    ex_names_to_pass: "list[str] | None" = raw_ex_names

    if path in ("/", "/index.html", "/movies"):
        kind, base = None, None
        filter_args = for_tags_args(args)
    elif path == "/tags":
        kind, base = "", None
        filter_args = for_tags_args(args)
    elif path.startswith("/tags/"):
        k = path[len("/tags/"):].strip("/").lower()
        if k not in TAG_KINDS:
            return ListRoute(matched=False, reason="unknown_tags_kind", path=path)
        kind, base = k, None
        filter_args = for_tags_args(args)
    elif path == "/search":
        if not (args.get("q") or "").strip():
            return ListRoute(matched=True, redirect="/tags", path=path)
        kind, base, search = "all", "/search", True
    elif path.startswith("/actors/") or path.startswith("/actor/"):
        prefix = "/actors/" if path.startswith("/actors/") else "/actor/"
        aid = path[len(prefix):].strip("/")
        if not aid:
            return ListRoute(matched=True, redirect="/tags", path=path)
        a_type = actor_type_arg(args, aid, actor_primary_type_fn)
        filter_args = for_actor_args(args, aid, a_type)
        ex_names_to_pass = raw_ex_names
        kind, base = "all", f"/actors/{aid}"
        meta_extra["actor_id"] = aid
    else:
        m_ent = ENTITY_ROUTE_RE.match(path)
        if not m_ent:
            return ListRoute(matched=False, path=path)
        route, raw_eid = m_ent.group(1), m_ent.group(2).strip("/")
        ent_kind, param, label = ENTITY_ROUTES[route]
        if not raw_eid:
            return ListRoute(matched=True, redirect="/tags", path=path)
        filter_args = for_entity_args(args, param, raw_eid)
        ex_names_to_pass = raw_ex_names
        kind, base = "all", f"/{route}/{urllib.parse.quote(raw_eid)}"
        meta_extra.update({"route": route, "entity_kind": ent_kind, "entity_param": param,
                           "entity_label": label, "eid": raw_eid})

    spec, set_cookies = parse_filter_spec(
        filter_args, kind=kind, base=base, tag_resolver=tag_resolver,
        cookie_header=cookie_header, apply_cookie_defaults=apply_cookie_defaults,
        raw_ex_names=ex_names_to_pass)
    if search and not spec.sort_explicit:
        spec = replace(spec, sort="relevance")
    try:
        page = max(1, int(args.get("page") or 1))
    except (TypeError, ValueError):
        page = 1

    return ListRoute(
        matched=True, spec=spec, page=page, path=path,
        set_cookies=tuple(set_cookies), search=search, **meta_extra)


def resolve_list_request(path: str, args: dict, *, tag_resolver, actor_primary_type_fn,
                         cookie_header: "str | None" = None,
                         apply_cookie_defaults: bool = True,
                         raw_query: str = "") -> ListRoute:
    """列表类请求入口：解析 URL → ListRoute（含 FilterSpec、page、set_cookies 等）。"""
    return parse_query(
        path, args, tag_resolver=tag_resolver, actor_primary_type_fn=actor_primary_type_fn,
        cookie_header=cookie_header, apply_cookie_defaults=apply_cookie_defaults,
        raw_query=raw_query)


def build_url(spec: FilterSpec, page=None, base=None, drop=None, lm=None,
              tag_names=None, **changes) -> str:
    """由 FilterSpec（及可选字段覆盖 changes）生成规范列表页 URL。

    base 默认取 spec.effective_base（dataclasses.replace 修改字段后自然保留原 base）；
    ex 默认输出规范 tag_id（如 ex=t0:45，多个以字面逗号分隔，tag_id 内特殊字符 percent-encode）；
    解析端同时兼容旧版 ex=中文标签名（含 %2C 编码逗号）。tag_names 仅为兼容旧调用签名保留。
    """
    s = replace(spec, **changes) if changes else spec
    if base is None:
        base = s.effective_base
    is_search = base == "/search"
    is_tags = base.startswith("/tags")
    params: list = []
    for p in C_TAG_PARAMS + ("c9",):
        if p == "c9":
            v = s.duration
        else:
            vals = s.c_params.get(p) or ()
            v = ",".join(vals)
        if v and drop != p:
            params.append((p, v))
    basic_vals = s.basic_values()
    if basic_vals and drop != "c10":
        params.append(("c10", ",".join(basic_vals)))
    if s.year and drop != "c11":
        params.append(("c11", str(s.year)))
    if s.tag and drop != "tag":
        params.append(("tag", s.tag))
    ex_ids = tuple(s.ex_tag_ids or ())
    # 记录 ex 应插入的位置（保持与旧版 urlencode 顺序完全一致：tag 之后）
    ex_pos_in_params = len(params)
    ex_encoded = ""
    if ex_ids and drop != "ex":
        ex_encoded = "ex=" + ",".join(
            urllib.parse.quote_plus(str(tid), safe=":") for tid in ex_ids)

    f = s.f or ""
    if is_search:
        if s.q:
            params.append(("q", s.q))
        if f and drop != "f":
            params.append(("f", f))
        if not SEARCH_F_TO_SCOPE.get(f):
            if (s.scope or "video") != "video":
                params.append(("scope", s.scope or "video"))
    elif not is_tags:
        if base.startswith("/actors/"):
            at = str(s.mtype) if s.mtype is not None else str(s.kind or "")
            if at in ("0", "1", "2", "3", "4"):
                params.append(("type", at))
        if f in ENTITY_FILTERS and drop != "f":
            params.append(("f", f))
        if s.t_values and drop != "t":
            params.append(("t", ",".join(s.t_values)))
    sort = s.sort or "date"
    if is_search:
        if sort == "date":
            params.append(("sb", "1"))
        elif sort in SORT_TYPE_OF:
            params.append(("sort_type", str(SORT_TYPE_OF[sort])))
        elif sort != "relevance":
            params.append(("sort", sort))
    elif not is_tags:
        if sort in SORT_TYPE_OF and sort != "date":
            params.append(("sort_type", str(SORT_TYPE_OF[sort])))
        elif sort not in ("date", "relevance"):
            params.append(("sort", sort))
    elif sort != "date":
        params.append(("sort", sort))
    if lm is not None:
        params.append(("lm", lm))
    if page is None:
        page = 1
    try:
        page = int(page)
    except (TypeError, ValueError):
        page = 1
    if page > 1:
        params.append(("page", str(page)))

    encoded = [urllib.parse.quote_plus(str(k)) + "=" + urllib.parse.quote_plus(str(v), safe=",")
               for k, v in params]
    if ex_encoded:
        encoded.insert(min(ex_pos_in_params, len(encoded)), ex_encoded)
    qs = "&".join(encoded)
    return base + ("?" + qs if qs else "")


def exclude_tags(spec: FilterSpec, tag_ids, *, remove: bool = False,
                 resolve_panel_fn=None, resolve_tag_fn=None) -> FilterSpec:
    """唯一排除切换逻辑：未排除→加入排除并移除冲突的包含条件；已排除→取消排除。

    比对全程基于规范 tag_id，不依赖字符串 canonical 重复比对。
    """
    t_int = spec.mtype
    ex = [t for t in spec.ex_tag_ids]
    tids = [str(x) for x in tag_ids if str(x or "").strip()]
    if remove:
        rm = set(tids)
        ex = [t for t in ex if t not in rm]
        return replace(spec, ex_tag_ids=tuple(ex))
    add_set = set(tids)
    ex = list(dict.fromkeys(ex + list(tids)))
    new_c = {}
    for p, vals in spec.c_params.items():
        kept = []
        for v in vals:
            tid = None
            if resolve_panel_fn is not None and t_int is not None:
                tid = resolve_panel_fn(t_int, p, v)
            if tid and tid in add_set:
                continue
            kept.append(v)
        if kept:
            new_c[p] = tuple(kept)
    new_tag = spec.tag
    if new_tag and t_int is not None and resolve_tag_fn is not None:
        if resolve_tag_fn(t_int, new_tag) in add_set:
            new_tag = ""
    return replace(spec, c_params=new_c, tag=new_tag, ex_tag_ids=tuple(ex))


def toggle_exclude_name(spec: FilterSpec, tag_name: str, *, remove: bool = False,
                        ctx=None) -> FilterSpec:
    """按显示标签名切换排除（供视图排除按钮调用）：通过 ctx 解析 tag_id 后走 exclude_tags。"""
    t_int = spec.mtype
    tid = None
    if t_int is not None and ctx is not None:
        tid = ctx.resolve_tag(t_int, tag_name)
    if not tid:
        names = ctx.tag_id_to_name if ctx is not None else {}
        for t in spec.ex_tag_ids:
            if names.get(t, t) == tag_name or t == tag_name:
                tid = t
                break
    if not tid:
        return spec
    return exclude_tags(
        spec, [tid], remove=remove,
        resolve_panel_fn=(ctx.resolve_panel if ctx is not None else None),
        resolve_tag_fn=(ctx.resolve_tag if ctx is not None else None))
