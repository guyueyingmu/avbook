"""
列表页通用组件：卡片、tabs、筛选面板、工具栏、分页、小卡片。
"""
from __future__ import annotations
from dataclasses import replace
from avbook import filtering, taxonomy
from avbook.constants import CURSOR_SORT_FIELDS
from .context import ViewContext, default_context
from .constants import CHEV_SVG, NAV_TYPES, TYPE_KIND
from .formatting import cover_of, esc, fmt_num, img_url, thumb_of
from .links import _add_empty_param, _basic_href, _cat_href, _exclude_href, list_url

# --------------------------------------------------------------------------
# 列表页组件
# --------------------------------------------------------------------------
def _card(m: dict, lm: str = "v", extra: str = "") -> str:
    mid = m.get("id") or ""
    num = m.get("number") or ""
    title = m.get("title") or m.get("origin_title") or ""
    # 大封面（lm=h）用完整封面 covers/，小封面（lm=v）用竖版缩略图 small_covers/
    img_src = thumb_of(m) if lm == "v" else cover_of(m)
    cover_badge = ""
    if m.get("can_play"):
        if m.get("has_cnsub"):
            cover_badge = '<span class="tag-can-play cnsub">中字可播放</span>'
        else:
            cover_badge = '<span class="tag-can-play">可播放</span>'

    score = m.get("score")
    try:
        sc = float(score or 0)
    except (TypeError, ValueError):
        sc = 0.0
    if sc > 0:
        gold = max(0, min(5, int(sc)))
        st = "".join('<span class="star">★</span>' if i < gold else '<span class="star gray">★</span>'
                     for i in range(5))
        rc = m.get("reviews_count") or 0
        score_text = f"{esc(score)}分" + (f", 由{fmt_num(rc)}人评价" if rc else "")
        if lm == "v":
            score_text = "<br> " + score_text
    else:
        st = '<span class="star gray">★</span>' * 5
        score_text = "暂无评分"
    score_html = (f'<div class="score"><span class="value"><span class="score-stars">{st}</span>'
                  f'&nbsp; {score_text}</span></div>')

    mag = int(m.get("magnets_count") or 0)
    tag_badge = ""
    if mag > 0:
        if m.get("has_cnsub"):
            tag_badge = '<span class="tag is-warning">含中字磁链</span>'
        else:
            tag_badge = '<span class="tag is-success">含磁链</span>'
    tags_html = f'<div class="tags has-addons">{tag_badge}</div>' if tag_badge else ""

    return f"""
<div class="item">
  <a href="/v/{esc(mid)}" class="box" title="{esc(title)}">
    <div class="cover">
      {cover_badge}
      <img loading="lazy" src="{esc(img_url(img_src))}" alt="{esc(num)}" />
    </div>
    <div class="video-title"><strong>{esc(num)}</strong> {esc(title)}</div>
    {score_html}
    <div class="meta">{esc(m.get("release_date") or "")}</div>
    {tags_html}
  </a>{extra}
</div>"""

def _tags_toggle_html() -> str:
    """收起/展开筛选面板 #tags 的按钮（与「大封面/小封面」同样式，位于排除模式按钮前）。"""
    return ('<button type="button" class="button is-small tags-toggle" data-tags-toggle '
            'aria-expanded="true" aria-controls="tags" title="收起或展开标签筛选面板">收起标签</button>')

def _exclude_toggle_html() -> str:
    """排除模式按钮（与「大封面/小封面」同样式，放在其前面；点击选中/再点取消，状态由 app.js 记忆）。"""
    return ('<button type="button" class="button is-small exclude-toggle" data-exclude-toggle '
            'aria-pressed="false" hidden title="开启后在每个标签旁显示排除按钮">排除模式</button>')

def _tabs(spec: filtering.FilterSpec, active_t: int) -> str:
    """类别 Tabs：切类别时完全清空筛选，href 只指向各类别列表页路径（不带任何参数）。
    c0..c7/c10 是类别局部的值，带着切类别会被另一类别按不同含义解释，所以一律不带。"""
    lis = []
    for t, name in NAV_TYPES:
        k = TYPE_KIND[t]
        href = "/tags" + ("/" + k if k else "")
        cls = ' class="is-active"' if t == active_t else ""
        lis.append(f'<li{cls}><a href="{esc(href)}"><span>{name}</span></a></li>')
    return f'<div class="tabs is-boxed"><ul>{"".join(lis)}</ul></div>'

def _active_tag(label: str, href: str, extra_cls: str = "") -> str:
    """已选中的筛选标签：整块可点击，点击即取消选择（× 仅为视觉提示）。"""
    cls = "tag is-info" + (" " + extra_cls if extra_cls else "")
    return (f'<a class="{cls}" href="{esc(href)}" title="点击取消选择">'
            f'{esc(label)}<span class="delete is-small" aria-hidden="true"></span></a>')

def _tags_panel(spec: filtering.FilterSpec, ctx: "ViewContext | None" = None) -> str:
    if ctx is None:
        ctx = default_context()
    c10 = spec.basic_values()
    t_int = spec.mtype if spec.mtype is not None else 0
    ex_ids = set(spec.ex_tag_ids)
    fav_ids = ctx.fav_tag_ids
    panel = taxonomy.panel(t_int)
    id_names = ctx.tag_id_to_name
    seen_tids: set = set()  # 同一标签在面板里只显示一次
    parts = ['<div id="tags"><dl>']
    for cat in panel["categories"]:
        cid, param, kind = cat["cid"], cat["param"], cat["kind"]
        if kind == "basic":
            active = list(c10)
        elif kind == "year":
            active = [spec.year] if spec.year else []
        elif kind == "duration":
            active = [spec.duration] if spec.duration else []
        else:
            active = list(spec.c_params.get(param) or ())
        cat_active = bool(active)
        expanded = (cid == 10) or cat_active
        dt_cls = "tag-category" if expanded else "collapse tag-category"
        parts.append(f'<dt class="{dt_cls}" id="tag-category-{cid}" data-cid="{cid}">')
        parts.append(
            f'<a href="javascript:void(0)" class="button is-small is-info is-outlined tag-expand" '
            f'data-active="{"true" if expanded else "false"}" data-cid="{cid}">'
            f'<span class="text">{"收起" if expanded else "更多"}</span>'
            f'<span class="icon">{CHEV_SVG}</span></a>')
        parts.append(f'<strong>{esc(cat["label"])}</strong>:')
        if kind == "basic":
            all_href = _add_empty_param(list_url(spec, page=1, drop="c10", ctx=ctx), "c10")
        else:
            all_href = list_url(spec, page=1, drop=param, ctx=ctx)
        all_cls = "tag is-info" if not cat_active else "tag"
        parts.append(f'<a class="{all_cls}" href="{esc(all_href)}">全部</a>')
        parts.append('<span class="tag_labels">')
        for t in cat["items"]:
            val, label = str(t["value"]), t["label"]
            if kind == "tag":
                # schema v3：面板项 tag_id = t{type}:{value}；库里没有对应标签的项不显示（点了必空）
                tid = ctx.panel_tid(t_int, val)
                if not tid or tid not in id_names or tid in seen_tids:
                    continue
                seen_tids.add(tid)
                can_exclude = True
            else:
                can_exclude = False
                tid = None
            is_fav = bool(kind == "tag" and tid and tid in fav_ids)
            fav_cls = " is-favorite" if is_fav else ""
            if kind == "basic":
                is_active = val in active
                href = _basic_href(spec, val, remove=is_active, ctx=ctx)
            else:
                is_active = val in active
                href = _cat_href(spec, param, val, ctx=ctx)
            if can_exclude and tid in ex_ids:
                cancel_href = _exclude_href(spec, label, remove=True, ctx=ctx, tag_id=tid)
                parts.append(
                    f'<span class="tag-item"><a class="tag is-danger tag-excluded" '
                    f'href="{esc(cancel_href)}" title="点击取消排除">'
                    f'<span class="tag-label">{esc(label)}</span>'
                    f'<span class="delete is-small" aria-hidden="true"></span></a></span>')
            elif is_active:
                active_html = _active_tag(label, href, extra_cls="is-favorite" if is_fav else "")
                if can_exclude:
                    ex_href = _exclude_href(spec, label, ctx=ctx, tag_id=tid)
                    parts.append(
                        f'<span class="tag-item">{active_html}'
                        f'<a class="tag-exclude-btn" href="{esc(ex_href)}" title="排除此标签" '
                        f'aria-label="排除 {esc(label)}">⊘</a></span>')
                else:
                    parts.append(active_html)
            else:
                link = f'<a class="tag{fav_cls}" href="{esc(href)}">{esc(label)}</a>'
                if can_exclude:
                    ex_href = _exclude_href(spec, label, ctx=ctx, tag_id=tid)
                    parts.append(
                        f'<span class="tag-item">{link}'
                        f'<a class="tag-exclude-btn" href="{esc(ex_href)}" title="排除此标签" '
                        f'aria-label="排除 {esc(label)}">⊘</a></span>')
                else:
                    parts.append(link)
        parts.append("</span>")
        parts.append("</dt>")
    parts.append("</dl></div>")
    return "\n".join(parts)

def _view_toolbar(spec: filtering.FilterSpec, base=None, sort_buttons=None, show_exclude: bool = False, ctx: "ViewContext | None" = None) -> str:
    """列表页工具栏：左侧排序按钮（搜索/实体页，仿 javdb .toolbar .button-group），右侧排除模式 + 大/小封面切换。"""
    if ctx is None:
        ctx = default_context()
    sort_html = ""
    if sort_buttons:
        sort = spec.sort or "date"
        btns = []
        for key, label in sort_buttons:
            href = list_url(replace(spec, sort=key), page=1, base=base, ctx=ctx)
            cls = "button is-small is-info is-selected" if sort == key else "button is-small"
            btns.append(f'<a class="{cls}" href="{esc(href)}">{esc(label)}</a>')
        sort_html = (f'<div class="button-group toolbar-sort"><div class="buttons has-addons">'
                     f'{"".join(btns)}</div></div>')
    lm = spec.lm or "v"
    h_href = list_url(spec, page=1, base=base, lm="h", ctx=ctx)
    v_href = list_url(spec, page=1, base=base, lm="v", ctx=ctx)
    h_cls = "button is-small is-info is-selected" if lm != "v" else "button is-small"
    v_cls = "button is-small is-info is-selected" if lm == "v" else "button is-small"
    exclude_html = (f'<div class="buttons has-addons toolbar-exclude">'
                    f'{_tags_toggle_html()}{_exclude_toggle_html()}</div>') if show_exclude else ""
    toolbar_btns = ctx.toolbar_buttons
    shortcut_html = "\n      ".join(
        f'<a class="button is-small toolbar-shortcut" href="{esc(it["href"])}">{esc(it["label"])}</a>'
        for it in toolbar_btns)
    return f"""
    <div class="toolbar video-toolbar list-toolbar">
      {shortcut_html}
      {sort_html}
      <div class="button-group toolbar-view">
        {exclude_html}
        <div class="buttons has-addons">
          <a class="{h_cls}" href="{esc(h_href)}">大封面</a>
          <a class="{v_cls}" href="{esc(v_href)}">小封面</a>
        </div>
      </div>
    </div>"""

def _pagination(spec: filtering.FilterSpec, result: dict, base=None, ctx: "ViewContext | None" = None) -> str:
    page = result["page"]
    if ctx is None:
        ctx = default_context()
    has_next = result.get("has_next")
    if page == 1 and not has_next:
        return ""

    def _with_param(url: str, name: str, value: str) -> str:
        return url + ("&" if "?" in url else "?") + f"{name}={value}"

    def link(p):
        return list_url(spec, page=p, base=base, ctx=ctx)

    def last_link():
        # 只有「尾页」链接带 lastpage=1（触发后端临时 count 并跳最后一页）
        return _with_param(list_url(spec, page=1, base=base, ctx=ctx), "lastpage", "1")

    items = result.get("items") or []
    sort_key = result.get("sort") or "date"
    fp = result.get("filter_fp") or ""
    cursor_ok = bool(fp) and sort_key in filtering.SORTS and bool(items)

    def cursor_link(direction, target_page):
        """上一页 / 下一页：用排序键+id 生成游标 token，后端 keyset 定位（不做 count/OFFSET）。"""
        item = items[0] if direction == "prev" else items[-1]
        value = item.get(CURSOR_SORT_FIELDS.get(sort_key, "release_date"))
        tok = filtering.encode_cursor(sort_key, value, item.get("id") or "", direction,
                               target_page, fp)
        u = list_url(spec, page=target_page, base=base, ctx=ctx)
        return _with_param(u, "cursor", tok)

    parts = []
    if page > 1:
        prev_href = cursor_link("prev", page - 1) if cursor_ok else link(page - 1)
        parts.append(f'<a rel="prev" class="pagination-previous" href="{esc(prev_href)}">上一页</a>')
    if has_next:
        next_href = cursor_link("next", page + 1) if cursor_ok else link(page + 1)
        parts.append(f'<a rel="next" class="pagination-next" href="{esc(next_href)}">下一页</a>')

    total = result.get("total")
    last_known = None
    if total:
        try:
            last_known = max(1, (int(total) + ctx.per_page - 1) // ctx.per_page)
        except (TypeError, ValueError):
            last_known = None
    window = 5
    if page <= window + 1:
        start = 1
        end = (page + window) if has_next else page
    else:
        start = page - window
        end = (page + window) if has_next else page
    if last_known:
        end = min(end, last_known)
        start = min(start, end)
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
        lis.append(f'<li><a class="pagination-link pagination-last" href="{esc(last_link())}" '
                   f'title="即时统计总数后跳到最后一页">尾页</a></li>')
    return (f'<nav class="pagination" role="navigation" aria-label="pagination">{"".join(parts)}'
            f'<ul class="pagination-list">{"".join(lis)}</ul></nav>')

def _tile(item: dict) -> str:
    mid = item.get("id") or ""
    num = item.get("number") or ""
    title = item.get("title") or ""
    return f"""
          <a class="tile-item" href="/v/{esc(mid)}" title="{esc(num)} {esc(title)}">
            <img loading="lazy" src="{esc(img_url(thumb_of(item)))}" alt="{esc(num)}">
            <div class="video-number">{esc(num)}</div>
            <div class="video-title">{esc(title)}</div>
          </a>"""
