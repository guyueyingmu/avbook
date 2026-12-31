"""
清单页、收藏/想看等集合页模板（纯渲染）。
"""
from __future__ import annotations
import urllib.parse
from .context import ViewContext, default_context
from .components import _card
from .formatting import esc, fmt_num, img_url
from .layout import STYLE_LINKS, _footer, _nav, _search_bar


def _simple_pagination(page: int, has_next: bool, base_path: str,
                       query: "dict | None" = None) -> str:
    """清单集合页分页（base_path?page=N；query 为需保留的额外查询参数）。"""
    if page <= 1 and not has_next:
        return ""

    def link(p):
        params = dict(query or {})
        params["page"] = p
        return f"{base_path}?{urllib.parse.urlencode(params)}"

    parts = []
    if page > 1:
        parts.append(f'<a rel="prev" class="pagination-previous" href="{esc(link(page - 1))}">上一页</a>')
    if has_next:
        parts.append(f'<a rel="next" class="pagination-next" href="{esc(link(page + 1))}">下一页</a>')
    window = 5
    if page <= window + 1:
        start = 1
        end = (page + window) if has_next else page
    else:
        start = page - window
        end = (page + window) if has_next else page
    lis = []
    if page > 1:
        lis.append(f'<li><a class="pagination-link pagination-first" href="{esc(link(1))}">首页</a></li>')
    if start > 1:
        lis.append('<li><span class="pagination-ellipsis">&hellip;</span></li>')
    for p in range(start, end + 1):
        if p == page:
            lis.append(f'<li><a class="pagination-link is-current" href="{esc(link(p))}">{p}</a></li>')
        else:
            lis.append(f'<li><a class="pagination-link" href="{esc(link(p))}">{p}</a></li>')
    if has_next:
        lis.append('<li><span class="pagination-ellipsis">&hellip;</span></li>')
    return (f'<nav class="pagination" role="navigation" aria-label="pagination">{"".join(parts)}'
            f'<ul class="pagination-list">{"".join(lis)}</ul></nav>')

def lists_page(lists: "list[dict]", counts: dict, fav_actors: "list[dict] | None" = None,
               fav_entities: "list[dict] | None" = None, ctx: "ViewContext | None" = None) -> str:
    """清单总览页 /lists：想看、看过入口 + 自定义清单列表 + 收藏的演员/导演/片商/系列 + 新建清单。"""
    if ctx is None:
        ctx = default_context()
    want_n = int(counts.get("want") or 0)
    watched_n = int(counts.get("watched") or 0)
    cards = []
    for lst in lists:
        lid = lst["id"]
        cards.append(f"""
      <div class="list-card" data-list-card="{lid}">
        <a class="list-card-main" href="/lists/{lid}">
          <strong class="list-card-name">{esc(lst["name"])}</strong>
          <span class="list-card-count">{fmt_num(lst.get("count") or 0)} 部影片</span>
        </a>
        <button type="button" class="list-card-del" data-list-delete="{lid}" data-list-name="{esc(lst["name"])}" title="删除清单">删除</button>
      </div>""")
    custom_html = ("".join(cards) if cards
                   else '<div class="empty">还没有自定义清单，请在上方新建。</div>')
    fav_cards = []
    for a in (fav_actors or []):
        aid = a.get("actor_id") or ""
        aname = a.get("name") or aid
        av = img_url(a.get("avatar_url") or "") if a.get("avatar_url") else ""
        img_tag = (f'<img class="actor-fav-avatar" src="{esc(av)}" alt="{esc(aname)}" loading="lazy">'
                   if av else '<span class="actor-fav-avatar placeholder"></span>')
        fav_cards.append(f"""
      <div class="actor-fav-card" data-actor-card="{esc(aid)}">
        <a class="actor-fav-main" href="/actors/{esc(aid)}">
          {img_tag}
          <span class="actor-fav-info">
            <strong class="actor-fav-name">{esc(aname)}</strong>
            <span class="actor-fav-count">{fmt_num(a.get("movie_count") or 0)} 部影片</span>
          </span>
        </a>
        <button type="button" class="actor-fav-remove" data-actor-unfavorite="{esc(aid)}" data-actor-name="{esc(aname)}" title="取消收藏">取消收藏</button>
      </div>""")
    fav_html = ("".join(fav_cards) if fav_cards
                else '<div class="empty">还没有收藏演员，可在演员页点「收藏」加入。</div>')
    entity_routes = {"director": "directors", "maker": "makers",
                     "series": "series", "publisher": "publishers",
                     "video_code": "video_codes"}
    entity_sections = []
    for grp in (fav_entities or []):
        kind = grp.get("kind") or ""
        label = grp.get("label") or kind
        route = entity_routes.get(kind, kind)
        ecards = []
        for e in (grp.get("items") or []):
            eid = e.get("entity_id") or ""
            ename = e.get("name") or eid
            ecards.append(f"""
      <div class="actor-fav-card entity-fav-card" data-entity-card="{esc(kind)}:{esc(eid)}">
        <a class="actor-fav-main" href="/{esc(route)}/{esc(eid)}">
          <span class="actor-fav-info">
            <strong class="actor-fav-name">{esc(ename)}</strong>
            <span class="actor-fav-count">{fmt_num(e.get("movie_count") or 0)} 部影片</span>
          </span>
        </a>
        <button type="button" class="actor-fav-remove" data-entity-unfavorite="{esc(eid)}" data-entity-kind="{esc(kind)}" data-entity-name="{esc(ename)}" title="取消收藏">取消收藏</button>
      </div>""")
        ebody = ("".join(ecards) if ecards
                 else f'<div class="empty">还没有收藏{esc(label)}，可在{esc(label)}页点「收藏」加入。</div>')
        entity_sections.append(
            f'<div class="list-section-head">收藏的{esc(label)}</div>'
            f'<div class="actor-fav-list">{"".join(ecards) if ecards else ebody}</div>')
    entity_sections_html = "".join(entity_sections)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>清单 | JavDB 成人影片数据库</title>
{STYLE_LINKS}
<link rel="icon" href="/static/favicon.ico" sizes="any">
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
</head>
<body>
{_nav(None, active="lists", ctx=ctx)}
<section class="section">
  <div class="container">
    {_search_bar("", "video")}
    <h3 class="title main-title">清单</h3>
    <div class="lists-page">
      <div class="list-index">
        <a class="list-card special" href="/lists/want">
          <span class="list-card-main">
            <strong class="list-card-name">想看</strong>
            <span class="list-card-count">{fmt_num(want_n)} 部影片</span>
          </span>
        </a>
        <a class="list-card special" href="/lists/watched">
          <span class="list-card-main">
            <strong class="list-card-name">看过</strong>
            <span class="list-card-count">{fmt_num(watched_n)} 部影片</span>
          </span>
        </a>
      </div>
      <div class="list-section-head">我的清单</div>
      <div class="list-create-bar">
        <input type="text" class="list-create-input" maxlength="50" placeholder="输入新清单名称（最多 50 字）" autocomplete="off">
        <button type="button" class="list-create-btn" data-list-create>新建清单</button>
      </div>
      <div class="list-index">{custom_html}</div>
      <div class="list-section-head">收藏的演员</div>
      <div class="actor-fav-list">{fav_html}</div>
      {entity_sections_html}
    </div>
  </div>
</section>
{_footer(ctx=ctx)}
<script src="/static/core.js"></script>
<script src="/static/lists.js"></script>
</body>
</html>"""

def collection_page(kind: str, title: str, items: "list[dict]", page: int, has_next: bool,
                    total: int, base_path: str, list_meta: "dict | None" = None, ctx: "ViewContext | None" = None) -> str:
    """清单集合页：kind = want / watched / custom。"""
    if ctx is None:
        ctx = default_context()
    is_custom = kind == "custom"
    if is_custom:
        lid = (list_meta or {}).get("id") or ""
        lname = (list_meta or {}).get("name") or title
        empty_msg = "清单里还没有影片，可在影片详情页点「存入清单」加入。"
        head_extra = f"""
      <div class="collection-tools">
        <input type="text" class="collection-rename-input" maxlength="50" value="{esc(lname)}" aria-label="清单名称">
        <button type="button" class="button is-info" data-list-rename="{esc(lid)}">重命名</button>
        <button type="button" class="button is-danger" data-list-delete="{esc(lid)}" data-list-name="{esc(lname)}">删除清单</button>
      </div>"""
        page_title = f"{lname} | 清单"
    else:
        lid = ""
        empty_msg = "还没有标记想看的影片。" if kind == "want" else "还没有标记看过的影片。"
        head_extra = ""
        page_title = f"{title} | 清单"

    cards = []
    for m in items:
        mid = m.get("id") or ""
        if is_custom:
            btn = (f'<button type="button" class="collection-remove" data-list-remove="{esc(mid)}" '
                   f'data-list-id="{esc(lid)}">移出清单</button>')
        else:
            btn = (f'<button type="button" class="collection-remove" data-unmark="{esc(kind)}" '
                   f'data-movie-id="{esc(mid)}">移出</button>')
        cards.append(_card(m, "h", extra=btn))
    grid = "".join(cards)
    if not grid:
        grid = f'<div class="empty" style="grid-column:1/-1">{esc(empty_msg)}</div>'
    pag = _simple_pagination(page, has_next, base_path)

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
{_nav(None, active="lists", ctx=ctx)}
<section class="section">
  <div class="container">
    {_search_bar("", "video")}
    <div class="collection-back"><a href="/lists">← 返回清单</a></div>
    <div class="collection-head">
      <h3 class="title main-title collection-title">{esc(title)}</h3>
      <span class="collection-count">共 {fmt_num(total)} 部影片</span>
      {head_extra}
    </div>
    <div class="movie-list h cols-4 vcols-8">{grid}</div>
    {pag}
  </div>
</section>
{_footer(ctx=ctx)}
<script src="/static/core.js"></script>
<script src="/static/lists.js"></script>
</body>
</html>"""
