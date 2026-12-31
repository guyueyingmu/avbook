"""
列表/搜索/演员/LTX/404 页面模板（纯渲染）。
"""
from __future__ import annotations
from dataclasses import replace
from avbook import taxonomy, filtering
from avbook.constants import LTX_MAGNET_KEYWORD, LTX_MAGNET_SINCE, LTX_TAG_NAME, TYPE_NAMES
from .context import ActorContextVM, ViewContext, default_context
from .components import _active_tag, _card, _pagination, _tabs, _tags_panel, _view_toolbar
from .constants import ACTOR_BASIC_TABS, CHEV_SVG, ENTITY_SORT_BUTTONS, SEARCH_SORT_BUTTONS
from .formatting import esc, fmt_num, img_url
from .layout import STYLE_LINKS, _footer, _nav, _search_bar
from .links import _exclude_href, list_url
from .lists_page import _simple_pagination

def _actor_tags_panel(spec: filtering.FilterSpec, base: str, actor: dict, ctx: "ViewContext | None" = None,
                      actor_ctx: "ActorContextVM | None" = None) -> str:
    """演员页分类筛选面板（仿目标站 .actor-tags：全部 + 基础筛选 + 按数量排序的标签）。

    按演员页的 type 参数选择对应类别面板（无 type 时回退有码 panel 0）；
    多个 t 值可同时选中（逗号分隔，组间 AND 同时包含）；已选项再点一次移除。"""
    if ctx is None:
        ctx = default_context()
    t_int = spec.mtype if spec.mtype in TYPE_NAMES else 0
    actx = actor_ctx or ActorContextVM()
    counts = actx.label_counts
    tvals = list(spec.t_values)
    active = set(tvals)

    def toggle_href(val: str) -> str:
        vs = list(tvals)
        if val in vs:
            vs.remove(val)
        else:
            vs.append(val)
        return list_url(replace(spec, t_values=tuple(vs)), page=1, base=base, ctx=ctx)

    parts = []
    all_cls = "tag is-medium" if tvals else "tag is-medium is-link"
    parts.append(f'<a href="{esc(list_url(replace(spec, t_values=()), page=1, base=base, ctx=ctx))}" class="{all_cls}">全部</a>')
    for key, label in ACTOR_BASIC_TABS:
        cls = "tag is-medium is-link" if key in active else "tag is-medium"
        href = toggle_href(key)
        parts.append(f'<a class="{cls}" href="{esc(href)}">{esc(label)}</a>')
    items = []
    for _param, value, label, tag in taxonomy.tag_items(t_int):
        cid = taxonomy.concept_of(t_int, tag)
        cnt = counts.get(cid, 0)
        if cnt > 0:
            items.append((cnt, label, value, cid))
    items.sort(key=lambda z: (-z[0], z[1]))
    fav_ids = ctx.fav_tag_ids
    # 已选筛选时，把存在于当前结果集中的其他标签标成绿色（is-success）
    result_tags = actx.result_tag_counts if tvals else {}
    for cnt, label, val, cid in items:
        href = toggle_href(val)
        tid = ctx.panel_tid(t_int, val)
        fav_cls = " is-favorite" if tid and tid in fav_ids else ""
        if val in active:
            parts.append(f'<a class="tag is-medium is-link{fav_cls}" href="{esc(href)}">{esc(label)}({cnt})</a>')
        elif cid and result_tags.get(cid, 0) > 0:
            parts.append(f'<a class="tag is-medium is-success{fav_cls}" href="{esc(href)}" '
                         f'title="存在于当前筛选结果中">{esc(label)}({cnt})</a>')
        else:
            parts.append(f'<a class="tag is-medium{fav_cls}" href="{esc(href)}">{esc(label)}({cnt})</a>')
    expanded = bool(tvals)
    cls = "content" if expanded else "content collapse"
    text = "收起" if expanded else "更多"
    return f"""
    <div class="actor-tags tags">
      <div class="{cls}">
        <a class="button is-link is-outlined tag-expand" href="javascript:;" data-active="{"true" if expanded else "false"}">
          <span class="text">{text}</span><span class="icon">{CHEV_SVG}</span>
        </a>
        {''.join(parts)}
      </div>
    </div>"""

def list_page(spec: filtering.FilterSpec, result: dict, base: "str | None" = None, actor: "dict | None" = None,
              search_heading: str = "", entity: "dict | None" = None, ctx: "ViewContext | None" = None,
              actor_ctx: "ActorContextVM | None" = None) -> str:
    """列表 / 搜索 / 演员作品页（直接消费 FilterSpec）。"""
    if ctx is None:
        ctx = default_context()
    page_base = base if base is not None else spec.effective_base
    t_int = spec.mtype if spec.mtype in TYPE_NAMES else None
    is_tags = page_base.startswith("/tags")
    is_search = page_base == "/search"

    # 标题与 <title>
    if is_tags:
        heading = "类别"
        page_title = f"{TYPE_NAMES.get(t_int or 0, '有码')}分类筛选"
    elif actor:
        heading = "演员作品"
        page_title = f"{actor.get('name') or actor.get('actor_id') or ''} 演员作品"
    else:
        heading = search_heading or "检索结果"
        page_title = heading

    tabs_html = _tabs(spec, t_int) if is_tags and t_int is not None else ""
    tags_html = _tags_panel(spec, ctx=ctx) if is_tags else ""
    actor_tags_html = ""
    sort_buttons = None
    is_actor_page = page_base.startswith("/actors/")
    if is_tags:
        sort_buttons = ENTITY_SORT_BUTTONS
    if page_base:
        if is_actor_page:
            sort_buttons = ENTITY_SORT_BUTTONS
            actor_tags_html = _actor_tags_panel(spec, page_base, actor or {}, ctx=ctx, actor_ctx=actor_ctx)
        else:
            sort_buttons = SEARCH_SORT_BUTTONS if is_search else ENTITY_SORT_BUTTONS
    list_notice = ""
    if spec.f == "list":
        list_notice = ('<div class="notice warn"><span>本地展示站清单功能请前往 '
                       '<a href="/lists">清单页面</a> 查看与管理。</span></div>')

    extra_parts = []
    if spec.tag:
        href = list_url(spec, page=1, base=base, drop="tag", ctx=ctx)
        extra_parts.append(f'<div class="extra-tag"><strong>标签：</strong>'
                           f'{_active_tag(spec.tag, href)}</div>')
    if spec.ex_tag_ids:
        chips = []
        ex_names = spec.ex_names(ctx.tag_id_to_name)
        for tid, nm in zip(spec.ex_tag_ids, ex_names):
            href = _exclude_href(spec, nm, remove=True, base=base, ctx=ctx, tag_id=tid)
            chips.append(
                f'<a class="tag is-danger tag-excluded" href="{esc(href)}" title="点击取消排除">'
                f'<span class="tag-label">{esc(nm)}</span>'
                f'<span class="delete is-small" aria-hidden="true"></span></a>')
        clear_href = list_url(spec, page=1, base=base, drop="ex", ctx=ctx)
        extra_parts.append(
            f'<div class="extra-tag excluded-tags"><strong>排除：</strong>{"".join(chips)}'
            f'<a class="excluded-clear" href="{esc(clear_href)}">清除排除</a></div>')
    extra_tag = "\n    ".join(extra_parts)

    # 搜索命中的演员
    actors_hit = ""
    if spec.scope == "actor" and spec.q and not actor:
        actors = result.get("meta", {}).get("actors") or []
        if actors:
            chips = []
            for a in actors[:24]:
                av = img_url(a.get("avatar_url") or "") if a.get("avatar_url") else ""
                img_tag = f'<img src="{esc(av)}" alt="">' if av else ""
                chips.append(f'<a class="hit-actor" href="/actors/{esc(a["actor_id"])}">{img_tag}{esc(a["name"])}</a>')
            actors_hit = (f'<div class="hit-actors-wrap"><div class="hit-title">匹配的演员（{len(actors)}）</div>'
                          f'<div class="hit-actors">{"".join(chips)}</div></div>')
        else:
            actors_hit = '<div class="notice warn"><span>没有找到名称匹配的演员，请尝试其它关键字。</span></div>'

    # 演员页头（仿目标站 .section-columns：方形头像 + 姓名 + 「N 部影片」统计）
    actor_head = ""
    if actor:
        av = img_url(actor.get("avatar_url") or "") if actor.get("avatar_url") else ""
        aid = actor.get("actor_id") or ""
        aname = actor.get("name") or aid
        cnt = (actor_ctx.movie_count if actor_ctx is not None else 0) if aid else 0
        avatar_html = (f'<div class="actor-avatar"><img class="avatar" src="{esc(av)}" '
                       f'alt="{esc(aname)}"></div>') if av else ""
        fav = bool(actor.get("favorited"))
        fav_cls = "is-danger" if fav else "is-info"
        fav_label = "取消收藏" if fav else "收藏"
        fav_title = "取消收藏" if fav else "加入收藏"
        fav_btn = ""
        if aid:
            fav_btn = f"""
    <div class="actor-favorite-row">
      <button type="button" class="button actor-fav-btn {fav_cls}" data-actor-favorite="{esc(aid)}" data-favorited="{'true' if fav else 'false'}" aria-pressed="{'true' if fav else 'false'}" title="{fav_title}">
        <span class="icon is-small"><svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg></span>
        <span class="actor-fav-label">{fav_label}</span>
      </button>
    </div>"""
        actor_head = f"""
    <div class="actor-head">
      {avatar_html}
      <div class="actor-meta">
        <h1 class="actor-name">{esc(aname)}</h1>
        <div class="sub">{fmt_num(cnt)} 部影片</div>
      </div>
    </div>{fav_btn}"""

    # 演员页类型切换（跨类型演员才显示）：/actors/<id>?type=N
    actor_types_html = ""
    if is_actor_page and actor:
        aid = actor.get("actor_id") or ""
        tc = (actor_ctx.type_counts if actor_ctx is not None else {}) if aid else {}
        if len(tc) > 1:
            lis = []
            for tp in sorted(tc):
                nm = TYPE_NAMES.get(tp, str(tp))
                cls = ' class="is-active"' if tp == t_int else ""
                lis.append(f'<li{cls}><a href="/actors/{esc(aid)}?type={tp}">'
                           f'<span>{esc(nm)}</span><span class="count">{tc[tp]}</span></a></li>')
            actor_types_html = (f'<div class="tabs is-boxed actor-type-tabs"><ul>'
                                f'{"".join(lis)}</ul></div>')

    # 实体页头（仿目标站 .section-columns / .section-addition：副标题 + 名称 + 收藏按钮）
    entity_head = ""
    if entity:
        kind = entity.get("kind") or ""
        eid = entity.get("id") or ""
        ename = entity.get("name") or eid
        elabel = entity.get("label") or ""
        efav = bool(entity.get("favorited"))
        efav_cls = "is-danger" if efav else "is-info"
        efav_label = "取消收藏" if efav else "收藏"
        efav_title = "取消收藏" if efav else "加入收藏"
        entity_head = f"""
    <div class="section-columns">
      <h2 class="title is-4 section-title">
        <span class="section-subtitle">{esc(elabel)}</span>
        <span class="section-name">{esc(ename)}</span>
      </h2>
    </div>
    <div class="section-addition actor-favorite-row">
      <button type="button" class="button actor-fav-btn entity-fav-btn {efav_cls}" data-entity-favorite="{esc(eid)}" data-entity-kind="{esc(kind)}" data-entity-label="{esc(elabel)}" data-favorited="{'true' if efav else 'false'}" aria-pressed="{'true' if efav else 'false'}" title="{efav_title}">
        <span class="icon is-small"><svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"/></svg></span>
        <span class="actor-fav-label entity-fav-label">{efav_label}</span>
      </button>
    </div>"""
    heading_html = "" if (entity_head or is_tags) else f'<h3 class="title main-title">{esc(heading)}</h3>'

    lm = spec.lm or "v"
    grid = "".join(_card(m, lm) for m in result["items"])
    if not grid:
        grid = '<div class="empty" style="grid-column:1/-1">没有符合条件的影片，请调整筛选条件或关键字。</div>'
    pag = _pagination(spec, result, base=base, ctx=ctx)
    view_bar = _view_toolbar(spec, base=base, sort_buttons=sort_buttons, show_exclude=is_tags, ctx=ctx)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(page_title)} | JavDB 成人影片数据库</title>
{STYLE_LINKS}
<link rel="icon" href="/static/favicon.ico" sizes="any">
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
</head>
<body>
{_nav(t_int, ctx=ctx)}
<section class="section">
  <div class="container">
    {_search_bar(spec.q, spec.scope)}
    {actor_head}
    {actor_types_html}
    {entity_head}
    {heading_html}
    {tabs_html}
    {tags_html}
    {extra_tag}
    {actors_hit}
    {list_notice}
    {view_bar}
    {actor_tags_html}
    <div class="movie-list {lm} cols-4 vcols-8">{grid}</div>
    {pag}
  </div>
</section>
{_footer(ctx=ctx)}
<script src="/static/core.js"></script>
<script src="/static/lists.js"></script>
<script src="/static/list.js"></script>
</body>
</html>"""

def ltx_page(result: dict, base_path: str = "/ltx", ctx: "ViewContext | None" = None) -> str:
    """LTX 磁力候选页：磁力 created_at > since（可选，默认 2026-01-01）且 name 含 LTX，但影片标签不含「LTX破解」。"""
    if ctx is None:
        ctx = default_context()
    items = result.get("items") or []
    page = result.get("page") or 1
    since = result.get("since") or LTX_MAGNET_SINCE
    grid = "".join(_card(m, "h") for m in items)
    if not grid:
        grid = '<div class="empty" style="grid-column:1/-1">没有符合条件的影片。</div>'
    pag_query = {"since": since} if since != LTX_MAGNET_SINCE else None
    pag = _simple_pagination(page, bool(result.get("has_next")), base_path, pag_query)
    cond = (f"磁力建立日期 &gt; <strong>{esc(since)}</strong>、磁力名称包含「{esc(LTX_MAGNET_KEYWORD)}」，"
            f"且影片标签不含「{esc(LTX_TAG_NAME)}」")
    filter_form = f"""
    <form class="ltx-filter" method="get" action="{esc(base_path)}">
      <label for="ltx-since">磁力建立日期 &gt;</label>
      <input id="ltx-since" type="date" name="since" value="{esc(since)}" maxlength="10">
      <button type="submit" class="button is-info">套用</button>
      <a class="button" href="{esc(base_path)}">重置为 {esc(LTX_MAGNET_SINCE)}</a>
    </form>"""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LTX 磁力待标记 | JavDB 成人影片数据库</title>
{STYLE_LINKS}
<link rel="icon" href="/static/favicon.ico" sizes="any">
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
</head>
<body>
{_nav(None, ctx=ctx)}
<section class="section">
  <div class="container">
    {_search_bar("", "video")}
    <div class="collection-head">
      <h3 class="title main-title collection-title">LTX 磁力待标记</h3>
      <span class="collection-count">第 {page} 页</span>
    </div>
    {filter_form}
    <div class="notice"><span>条件：{cond}；按发布日期新→旧排序。</span></div>
    <div class="movie-list h cols-4 vcols-8">{grid}</div>
    {pag}
  </div>
</section>
{_footer(ctx=ctx)}
<script src="/static/core.js"></script>
<script src="/static/lists.js"></script>
<script src="/static/list.js"></script>
</body>
</html>"""

def not_found_page(mid: str, message: str, title_prefix: str = "找不到影片", ctx: "ViewContext | None" = None) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>未找到 {esc(mid)} | JavDB 成人影片数据库</title>
{STYLE_LINKS}
<link rel="icon" href="/static/favicon.ico" sizes="any">
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
</head>
<body>
{_nav(0, ctx=ctx)}
<section class="section"><div class="container">
  {_search_bar("", "video")}
  <div class="card">
    <h3 class="title main-title">{esc(title_prefix)} {esc(mid)}</h3>
    <div class="notice warn"><span>{esc(message)}</span></div>
    <p><a href="/tags">返回首页</a></p>
  </div>
</div></section>
{_footer(ctx=ctx)}
</body>
</html>"""
