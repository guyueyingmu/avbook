"""
影片详情页模板与磁力/标签编辑弹窗组件（纯渲染）。
"""
from __future__ import annotations
import urllib.parse
from avbook.constants import TYPE_NAMES
from .context import ViewContext, default_context
from .components import _tile
from .formatting import cover_of, esc, fmt_num, fmt_size, img_url, video_code_of
from .layout import STYLE_LINKS, _footer, _nav, _search_bar
from .links import tag_display_label, tag_href

# --------------------------------------------------------------------------
# 详情页
# --------------------------------------------------------------------------
def _magnet_item(it: dict, idx: int = 0) -> str:
    """磁链/ED2K 行（仿真实站 .magnet-links .item：名称 + 标签 + 大小 + 日期 + 复制/下载 按钮）。"""
    itype = (it.get("type") or "magnet").lower()
    name = it.get("name") or ""
    url = it.get("url") or ""
    locked = bool(it.get("locked")) or (itype == "ed2k" and not url)
    tags = [str(x) for x in (it.get("tags") or [])]
    if itype == "ed2k" and "ED2K" not in [x.upper() for x in tags]:
        tags.append("ED2K")
    tag_html = []
    for t in tags:
        tu = t.upper()
        if tu == "高清":
            cls = "is-primary is-light"
        elif tu == "字幕":
            cls = "is-info is-light"
        elif tu == "ED2K":
            cls = "is-warning is-light"
        elif "破解" in t:
            cls = "is-danger is-light"
        else:
            cls = ""
        tag_html.append(f'<span class="tag is-small {cls}">{esc(t)}</span>')
    tags_html = f'<div class="tags">{"".join(tag_html)}</div>' if tag_html else ""

    meta_parts = []
    sz = fmt_size(it.get("size"))
    if sz:
        meta_parts.append(sz)
    if it.get("files_count"):
        meta_parts.append(f'{int(it["files_count"])}个文件')
    meta_html = f'<span class="meta">{esc(" ".join(meta_parts))}</span>' if meta_parts else ""

    if locked or not url:
        name_html = f'<span class="name" title="{esc(name)}">{esc(name)}</span>{tags_html}{meta_html}'
    elif itype == "ed2k":
        # ed2k：仅文件名套 <a> 链接到 ed2k 链接，标签/大小放在链接外
        name_html = (f'<a href="{esc(url)}" title="点击唤起 ED2K 客户端；右键点击可复制链接地址">'
                     f'<span class="name" title="{esc(name)}">{esc(name)}</span></a>'
                     f'{tags_html}{meta_html}')
    else:
        name_html = (f'<a href="{esc(url)}" title="右键点击并选择「复制链接地址」">'
                     f'<span class="name" title="{esc(name)}">{esc(name)}</span>{tags_html}{meta_html}</a>')

    date = str(it.get("created_at") or "")[:10]
    date_html = f'<div class="date"><span class="time">{esc(date)}</span></div>'

    buttons = []
    if url:
        buttons.append(f'<button class="button is-info is-small copy-to-clipboard" data-copy="{esc(url)}" type="button">复制</button>')
    if it.get("pikpak_url"):
        buttons.append(f'<a class="button is-info is-small" href="{esc(it["pikpak_url"])}" target="_blank" rel="noopener">下载</a>')
    elif url and not locked and itype != "ed2k":
        buttons.append(f'<a class="button is-info is-small" href="{esc(url)}" target="_blank" rel="noopener">下载</a>')
    if locked:
        buttons.append('<span class="button is-light is-small">需登录</span>')

    cls = "item magnet-item odd" if idx % 2 == 0 else "item magnet-item"
    # 排序用数据属性（仿目标站）：size 单位 MB、files 文件数、date 为 YYYYMMDD
    size_val = int(it.get("size") or 0)
    files_val = int(it.get("files_count") or 0)
    date_digits = "".join(ch for ch in date[:10] if ch.isdigit())
    return f"""
        <div class="{cls}" data-type="{esc(itype)}" data-rank="{idx}" data-size="{size_val}" data-files="{files_val}" data-date="{esc(date_digits)}">
          <div class="magnet-name">{name_html}</div>
          {date_html}
          <div class="buttons">{''.join(buttons)}</div>
        </div>"""

def _tag_edit_modal(mid: str, movie: dict, tag_edit: dict) -> str:
    """详情页类别标签编辑弹窗：顶部「我喜欢的标签」快捷分组 + 按当前类别面板分组列出可勾选标签。"""
    cats = tag_edit.get("categories") or []
    fav_tags = tag_edit.get("favorite_tags") or []
    if not cats and not fav_tags:
        return ""
    num = movie.get("number") or mid

    def _render_tags(tags) -> str:
        items = []
        for t in tags:
            checked = bool(t.get("checked"))
            base = bool(t.get("base"))
            cls = "tag-check"
            if checked and not base:
                cls += " is-user"
            elif not checked and base:
                cls += " is-removed"
            items.append(
                f'<label class="{cls}" data-tag-label>'
                f'<input type="checkbox" data-tag-cb data-tag-id="{esc(t["tag_id"])}" '
                f'data-initial="{"1" if checked else "0"}" data-base="{"1" if base else "0"}"'
                f'{" checked" if checked else ""}>'
                f'<span>{esc(t.get("label") or t.get("tag_id") or "")}</span></label>')
        return "".join(items)

    groups = []
    if fav_tags:
        groups.append(
            '<div class="tag-modal-cat tag-modal-fav" data-tag-cat>'
            '<div class="tag-modal-cat-title">★ 我喜欢的标签 '
            '<span class="tag-modal-hint">（勾选即自动保存，与下方分类同步勾选）</span>'
            '</div>'
            f'<div class="tag-modal-tags">{_render_tags(fav_tags)}</div></div>')
    for cat in cats:
        groups.append(
            f'<div class="tag-modal-cat" data-tag-cat>'
            f'<div class="tag-modal-cat-title">{esc(cat.get("label") or "")}</div>'
            f'<div class="tag-modal-tags">{_render_tags(cat.get("tags") or [])}</div></div>')
    return f"""
<div class="tag-modal" id="tag-edit-modal" data-movie-id="{esc(mid)}" aria-hidden="true">
  <div class="tag-modal-box" role="dialog" aria-modal="true" aria-labelledby="tag-modal-title">
    <div class="tag-modal-head">
      <strong id="tag-modal-title">编辑类别标签 · {esc(num)}</strong>
      <button type="button" class="tag-modal-close" data-tag-modal-close aria-label="关闭">×</button>
    </div>
    <div class="tag-modal-toolbar">
      <input type="search" class="tag-modal-search" placeholder="搜寻标签…" autocomplete="off" data-tag-search>
      <span class="tag-modal-hint">勾选＝包含该标签，取消勾选＝移除；勾选后自动保存，关闭弹窗后页面标签同步刷新</span>
    </div>
    <div class="tag-modal-body" data-tag-modal-body>
      {''.join(groups)}
      <div class="tag-modal-empty" hidden>没有符合的标签</div>
    </div>
    <div class="tag-modal-foot">
      <button type="button" class="button is-small is-light" data-tag-reset>重置为原始标签</button>
      <span class="tag-modal-hint" data-tag-save-status>勾选即自动保存</span>
      <span class="tag-modal-spacer"></span>
      <button type="button" class="button is-small is-info" data-tag-modal-close>关闭</button>
    </div>
  </div>
</div>"""

def _fill_info_blocks(mid: str, movie: dict, t_int: int, num: str, tags: list,
                      actors: list, mark: dict, user_lists: list,
                      ctx: "ViewContext", block) -> str:
    """填充信息面板各 block（番号/源/日期/时长/导演/片商/系列/发行/评分/类别/演员/操作/计数）。"""
    if num:
        code = video_code_of(num, str(movie.get("number_letter") or ""))
        if code:
            num_link = f'<a href="/video_codes/{urllib.parse.quote(code)}">{esc(num)}</a>'
        else:
            num_link = esc(num)
        block("番号", num_link,
              f' <button class="button is-white copy-to-clipboard" type="button" title="复制番号" '
              f'data-copy="{esc(num)}">⧉</button>')
    else:
        block("番号", "—")
    target_url = f"{ctx.target_base}/v/{urllib.parse.quote(mid)}"
    block("源", f'<a href="{esc(target_url)}" target="_blank" rel="noopener">{esc(target_url)}</a>')
    block("日期", esc(movie.get("release_date") or "—"))
    if movie.get("duration"):
        block("时长", f'{int(movie["duration"])} 分钟')
    if movie.get("director_name"):
        did = (movie.get("director_id") or "").strip()
        if did:
            href = f"/directors/{urllib.parse.quote(did)}"
        else:
            href = f"/search?scope=director&amp;q={urllib.parse.quote(movie['director_name'])}"
        block("导演", f'<a href="{href}">{esc(movie["director_name"])}</a>')
    if movie.get("maker_name"):
        mid_ = (movie.get("maker_id") or "").strip()
        if mid_:
            href = f"/makers/{urllib.parse.quote(mid_)}?f=download"
        else:
            href = f"/search?scope=maker&amp;q={urllib.parse.quote(movie['maker_name'])}"
        block("片商", f'<a href="{href}">{esc(movie["maker_name"])}</a>')
    if movie.get("series_name"):
        sid = (movie.get("series_id") or "").strip()
        if sid:
            href = f"/series/{urllib.parse.quote(sid)}"
        else:
            href = f"/search?scope=series&amp;q={urllib.parse.quote(movie['series_name'])}"
        block("系列", f'<a href="{href}">{esc(movie["series_name"])}</a>')
    if movie.get("publisher_name"):
        pid = (movie.get("publisher_id") or "").strip()
        if pid:
            block("发行", f'<a href="/publishers/{urllib.parse.quote(pid)}">{esc(movie["publisher_name"])}</a>')
        else:
            block("发行", esc(movie.get("publisher_name")))

    try:
        sc = float(movie.get("score") or 0)
    except (TypeError, ValueError):
        sc = 0.0
    rc = movie.get("reviews_count") or 0
    if sc > 0:
        gold = max(0, min(5, int(sc)))
        st = "".join('<span class="star">★</span>' if i < gold else '<span class="star gray">★</span>'
                     for i in range(5))
        block("评分", f'<span class="score-stars">{st}</span> {esc(movie.get("score"))}分, '
                      f'由{fmt_num(rc)}人评价')
    else:
        block("评分", "暂无评分")

    fav_ids = ctx.fav_tag_ids or ()
    tag_items = []
    for t in tags:
        if isinstance(t, dict):
            tid = str(t.get("tag_id") or "")
            tname = str(t.get("name") or "")
            source = t.get("source") or "main"
        else:
            tid, tname, source = "", str(t), "main"
        label = tag_display_label(tname, t_int, tid or None, ctx=ctx)
        href = tag_href(tname, t_int, tid or None, ctx=ctx)
        badge = '<span class="detail-tag-user">自定义</span>' if source == "user" else ""
        rm = (f'<button type="button" class="detail-tag-remove" data-tag-remove="{esc(tid)}" '
              f'title="移除标签" aria-label="移除标签">×</button>') if tid else ""
        fav_cls = " is-favorite" if tid and tid in fav_ids else ""
        tag_items.append(
            f'<span class="detail-tag{" is-user" if source == "user" else ""}{fav_cls}" data-tag-id="{esc(tid)}">'
            f'<a href="{esc(href)}">{esc(label)}</a>{badge}{rm}</span>')
    edit_btn = (f'<button type="button" class="button is-small tag-edit-open" '
                f'data-tag-edit="{esc(mid)}">＋ 编辑标签</button>')
    if tag_items:
        block("类别", f'<span class="detail-tags">{"".join(tag_items)}</span> {edit_btn}')
    else:
        block("类别", f'— {edit_btn}')

    if actors:
        a_links = []
        for a in actors:
            aid = a.get("actor_id") or ""
            nm = a.get("name") or aid
            cls = ' class="actor-female"' if (a.get("gender") or 0) == 0 else ""
            if aid:
                a_links.append(f'<a{cls} href="/actors/{esc(aid)}?type={t_int}">{esc(nm)}</a>')
            else:
                a_links.append(esc(nm))
        block("演员", ", ".join(a_links))
    else:
        block("演员", "—")

    # 操作按钮（本地状态：想看 / 看过 / 存入清单；「下载」锚点到磁链区）
    want_on = bool(mark.get("want"))
    watched_on = bool(mark.get("watched"))
    list_cnt = len(user_lists)
    want_cls = "button mark-btn is-info is-selected" if want_on else "button mark-btn"
    watched_cls = "button mark-btn is-info is-selected" if watched_on else "button mark-btn"
    list_cls = "button list-btn is-info is-selected" if list_cnt else "button list-btn"
    want_txt = "已想看" if want_on else "想看"
    watched_txt = "已看过" if watched_on else "看过"
    list_txt = f"已存入清单 ({list_cnt})" if list_cnt else "存入清单"
    blocks_tail = f"""
      <div class="panel-block review-buttons-row">
        <div class="buttons are-small">
          <button type="button" class="{want_cls}" data-mark-action="want" data-movie-id="{esc(mid)}" aria-pressed="{'true' if want_on else 'false'}">{want_txt}</button>
          <button type="button" class="{watched_cls}" data-mark-action="watched" data-movie-id="{esc(mid)}" aria-pressed="{'true' if watched_on else 'false'}">{watched_txt}</button>
          <button type="button" class="{list_cls}" data-open-list-modal data-movie-id="{esc(mid)}">{list_txt}</button>
        </div>
      </div>
      <div class="panel-block review-buttons-row">
        <div class="buttons are-small">
          <a class="button is-info is-outlined" href="#magnets">下载</a>
          <span class="button is-info is-outlined" title="本地展示站不支援">订正</span>
        </div>
      </div>"""
    return blocks_tail


def _preview_section(movie: dict, preview_images: list, cover_iu: str, num: str) -> str:
    """预告片 / 预览图区块（仿真实站 tile-images preview-images：首格预告片 + 预览图）。"""
    pv_url = movie.get("preview_video_url") or ""
    tiles = []
    if pv_url:
        tiles.append(
            f'<a class="preview-video-container" href="javascript:void(0)" '
            f'data-play-video="{esc(pv_url)}" data-poster="{esc(cover_iu)}" title="播放预告片">'
            f'<span>预告片</span><img src="{esc(cover_iu)}" class="video-cover" alt="预告片"></a>')
    for i, u in enumerate(preview_images):
        iu = img_url(u)
        tiles.append(
            f'<a class="tile-item preview-tile" href="{esc(iu)}" data-full="{esc(iu)}" '
            f'data-alt="{esc(num)} 预览图 {i + 1}">'
            f'<img loading="lazy" src="{esc(iu)}" alt="{esc(num)} 预览图 {i + 1}"></a>')
    if tiles:
        preview_body = f'<div class="tile-images preview-images">{"".join(tiles)}</div>'
    else:
        preview_body = '<div class="empty">本地库与 javdb.com 均无预览图 / 预告片</div>'
    return f"""
    <div class="columns">
      <div class="column">
        <article class="message video-panel">
          <div class="message-body">{preview_body}</div>
        </article>
      </div>
    </div>"""


def _magnets_section(movie: dict, magnets: list, msource: str) -> str:
    """磁链区（仿真实站 tabs：磁链 / 短评(N) / 相关清单 + .magnet-links 列表）。"""
    n_mag = sum(1 for x in magnets if (x.get("type") or "magnet") == "magnet")
    n_ed = sum(1 for x in magnets if (x.get("type") or "magnet") == "ed2k")
    src_label = {
        "app": ("本地库 magnets（App 接口）", "source-badge"),
        "web": ("本地库 magnets（网页抓取）", "source-badge web"),
        "db": ("本地库 magnets", "source-badge"),
        "web_ed2k": ("本地库 web_ed2k（网页抓取）", "source-badge web"),
        "live": ("实时抓取 javdb.com（匿名）", "source-badge live"),
    }.get(msource, ("本地库", "source-badge"))

    if magnets:
        sort_options = [
            ("default", "预设排序"),
            ("date", "日期（新→旧）"),
            ("size", "文件大小（大→小）"),
            ("size_asc", "文件大小（小→大）"),
            ("files", "文件数（少→多）"),
        ]
        sort_items = []
        for val, label in sort_options:
            active = val == "default"
            sort_items.append(
                f'<button type="button" aria-pressed="{"true" if active else "false"}" '
                f'class="button is-small{" active" if active else ""}" '
                f'data-magnet-sort="{val}">{esc(label)}</button>')
        toolbar = f"""
              <div class="magnet-toolbar" data-magnet-toolbar>
                <div class="buttons has-addons">
                  <button type="button" class="button is-small active" data-magnet-filter="all">全部 {len(magnets)}</button>
                  <button type="button" class="button is-small" data-magnet-filter="magnet">磁链 {n_mag}</button>
                  <button type="button" class="button is-small" data-magnet-filter="ed2k">ED2K {n_ed}</button>
                </div>
                <div class="buttons has-addons magnet-sort-buttons" role="group" aria-label="磁链排序">
                  {''.join(sort_items)}
                </div>
                <span class="{src_label[1]}">{src_label[0]}</span>
              </div>
              <div id="magnets-content" class="magnet-links">{''.join(_magnet_item(x, i) for i, x in enumerate(magnets))}</div>"""
    else:
        if (movie.get("magnets_count") or 0) > 0:
            empty_msg = "本地库缺少磁链。"
        else:
            empty_msg = "暂无磁链。"
        toolbar = f'<div class="empty">{esc(empty_msg)}</div>'

    comments = movie.get("comments_count") or 0
    reviews_tab = f"短评({comments})" if comments else "短评"
    reviews_body = (f"本地库仅记录短评数 {fmt_num(comments)} 条，未包含短评内容。"
                    if comments else "暂无短评。")
    return f"""
    <div class="columns">
      <div class="column">
        <div class="tabs no-bottom" data-video-tabs>
          <ul>
            <li class="is-active"><a href="javascript:void(0)" data-video-tab="magnets"><span>磁链</span></a></li>
            <!-- 短评 / 相关清单 暂时注释掉，需要时取消注释即可
            <li><a href="javascript:void(0)" data-video-tab="reviews"><span>{reviews_tab}</span></a></li>
            <li><a href="javascript:void(0)" data-video-tab="lists"><span>相关清单</span></a></li>
            -->
          </ul>
        </div>
        <div id="tabs-container">
          <div class="video-tab-pane" id="tab-magnets">
            <div id="magnets">
              <article class="message video-panel">
                <div class="message-body">{toolbar}</div>
              </article>
            </div>
          </div>
          <!-- 短评 / 相关清单 暂时注释掉，需要时取消注释即可
          <div class="video-tab-pane" id="tab-reviews" style="display:none">
            <article class="message video-panel"><div class="message-body">{esc(reviews_body)}</div></article>
          </div>
          <div class="video-tab-pane" id="tab-lists" style="display:none">
            <article class="message video-panel"><div class="message-body">暂无相关清单数据。</div></article>
          </div>
          -->
        </div>
      </div>
    </div>"""


def _related_section(rel_actor: list, rel_relative: list) -> str:
    """相关影片（仿真实站 message.video-panel + tile-images tile-small）。"""
    related_html = ""
    if rel_actor:
        related_html += f"""
    <div class="columns">
      <div class="column">
        <article class="message video-panel">
          <div class="message-header"><p>TA(们)还出演过</p></div>
          <div class="message-body"><div class="tile-images tile-small">{''.join(_tile(x) for x in rel_actor)}</div></div>
        </article>
      </div>
    </div>"""
    if rel_relative:
        related_html += f"""
    <div class="columns">
      <div class="column">
        <article class="message video-panel">
          <div class="message-header"><p>你可能也喜欢</p></div>
          <div class="message-body"><div class="tile-images tile-small">{''.join(_tile(x) for x in rel_relative)}</div></div>
        </article>
      </div>
    </div>"""
    return related_html


def _comments_section(mid: str, page_title: str, ctx: "ViewContext") -> str:
    """评论区（giscus，评论实体在 GitHub Discussions）：配置来自 ctx.giscus，关闭时不渲染。"""
    g = ctx.giscus
    if not g:
        return ""
    term = f'{g.get("term_prefix") or "movie"}:{mid}'
    attrs = " ".join([
        f'data-term="{esc(term)}"',
        f'data-repo="{esc(g.get("repo") or "")}"',
        f'data-repo-id="{esc(g.get("repo_id") or "")}"',
        f'data-category="{esc(g.get("category") or "")}"',
        f'data-category-id="{esc(g.get("category_id") or "")}"',
        f'data-mapping="{esc(g.get("mapping") or "")}"',
        f'data-theme="{esc(g.get("theme") or "")}"',
        f'data-lang="{esc(g.get("lang") or "")}"',
        f'data-title="{esc(page_title)}"',
    ])
    return f"""
    <div class="columns">
      <div class="column">
        <article class="message video-panel comment-panel" id="comment-section">
          <div class="message-header">
            <p>评论 <span class="hint">GitHub 账号登录后发言，内容存在讨论区</span></p>
          </div>
          <div class="message-body">
            <div class="comments" id="comment-box" {attrs}>
              <div class="loading">加载评论…</div>
            </div>
          </div>
        </article>
      </div>
    </div>"""


def detail_page(mid: str, d: dict, ctx: "ViewContext | None" = None) -> str:
    """d: {movie, tags, actors, magnets, magnet_source, preview_images, related_actor,
    related_relative, play_sources, summary, tag_edit, mark, user_lists}"""
    if ctx is None:
        ctx = default_context()
    movie = d["movie"]
    tags = d.get("tags") or []
    actors = d.get("actors") or []
    magnets = d.get("magnets") or []
    msource = d.get("magnet_source") or "db"
    preview_images = d.get("preview_images") or []
    rel_actor = d.get("related_actor") or []
    rel_relative = d.get("related_relative") or []
    mark = d.get("mark") or {}
    user_lists = d.get("user_lists") or []

    num = movie.get("number") or ""
    title = movie.get("title") or movie.get("origin_title") or ""
    mtype = movie.get("type")
    try:
        t_int = int(mtype) if mtype is not None else 0
    except (TypeError, ValueError):
        t_int = 0
    if t_int not in TYPE_NAMES:
        t_int = 0

    # 标题（仿真实站 h2.title.is-4）
    title_html = (f'<h2 class="title is-4"><strong>{esc(num)}</strong> '
                  f'<strong class="current-title">{esc(title)}</strong></h2>')
    summary_text = (movie.get("summary") or "").strip()
    summary_html = (f'<p class="movie-summary">{esc(summary_text)}</p>'
                    if summary_text else "")

    # 封面
    cover = cover_of(movie)
    cover_iu = img_url(cover)
    cover_html = f"""
      <div class="column column-video-cover">
        <a href="{esc(cover_iu)}" target="_blank" rel="noopener" title="查看封面大图">
          <img class="video-cover" width="600" height="404" src="{esc(cover_iu)}" alt="{esc(num)}">
        </a>
      </div>"""

    # 信息面板（仿真实站 nav.panel.movie-panel-info）
    blocks: list[str] = []

    def block(label, value_html, extra=""):
        first = " first-block" if not blocks else ""
        blocks.append(
            f'<div class="panel-block{first}"><strong>{esc(label)}:</strong> '
            f'<span class="value">{value_html}</span>{extra}</div>')

    blocks.append(_fill_info_blocks(mid, movie, t_int, num, tags, actors, mark, user_lists, ctx, block))
    want = movie.get("want_watch_count") or 0
    watched = movie.get("watched_count") or 0
    blocks.append(
        f'<div class="panel-block"><span class="is-size-7 has-text-grey">'
        f'{fmt_num(want)}人想看 , {fmt_num(watched)}人看过</span></div>')

    info_html = f'<nav class="panel movie-panel-info">{"".join(blocks)}</nav>'

    # 预告片 / 预览图
    preview_html = _preview_section(movie, preview_images, cover_iu, num)

    # 磁链区
    magnets_section = _magnets_section(movie, magnets, msource)

    # 相关影片
    related_html = _related_section(rel_actor, rel_relative)

    page_title = f"{num} {title}".strip() or mid
    tag_modal_html = _tag_edit_modal(mid, movie, d.get("tag_edit") or {})
    comments_html = _comments_section(mid, page_title, ctx)
    comments_script = ('<script src="/static/comments.js"></script>\n'
                       if comments_html else "")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta property="og:description" content="{esc(page_title)}（ID {esc(mid)}）">
<title>{esc(page_title)} | JavDB 成人影片数据库</title>
{STYLE_LINKS}
<link rel="icon" href="/static/favicon.ico" sizes="any">
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
</head>
<body>
{_nav(t_int, ctx=ctx)}
<section class="section">
  <div class="container">
    {_search_bar("", "video")}
    <div class="video-detail">
      {title_html}
      {summary_html}
      <div class="video-meta-panel">
        <div class="columns is-desktop">
          {cover_html}
          <div class="column">{info_html}</div>
        </div>
      </div>
      {preview_html}
      {magnets_section}
      {related_html}
      {comments_html}
    </div>
  </div>
</section>
{_footer(ctx=ctx)}
<div class="lightbox" id="lightbox">
  <button type="button" class="lb-close" aria-label="关闭">×</button>
  <button type="button" class="lb-prev" aria-label="上一张">‹</button>
  <img src="" alt="">
  <button type="button" class="lb-next" aria-label="下一张">›</button>
  <div class="lb-count"></div>
</div>
<div class="video-modal" id="video-modal">
  <button type="button" class="vm-close" aria-label="关闭">×</button>
  <video controls playsinline preload="none"></video>
  <div class="vm-msg"></div>
</div>
<div class="list-modal" id="list-modal" data-movie-id="{esc(mid)}" aria-hidden="true">
  <div class="list-modal-box" role="dialog" aria-modal="true" aria-labelledby="list-modal-title">
    <div class="list-modal-head">
      <strong id="list-modal-title">存入清单</strong>
      <button type="button" class="list-modal-close" aria-label="关闭">×</button>
    </div>
    <div class="list-modal-body">
      <div class="list-modal-items"></div>
      <div class="list-modal-empty" hidden>还没有清单，请在下方新建。</div>
    </div>
    <div class="list-modal-foot">
      <input type="text" class="list-modal-input" maxlength="50" placeholder="新清单名称（最多 50 字）" autocomplete="off">
      <button type="button" class="list-modal-new">新建并加入</button>
    </div>
  </div>
</div>
{tag_modal_html}
<script src="/static/hls.min.js"></script>
<script src="/static/core.js"></script>
<script src="/static/lists.js"></script>
<script src="/static/tag_queue.js"></script>
<script src="/static/detail.js"></script>
{comments_script}</body>
</html>"""
