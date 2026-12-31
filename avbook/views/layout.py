"""
页面框架：顶部导航、搜索栏、页脚。
"""
from __future__ import annotations
from avbook import filtering
from .context import ViewContext, default_context
from .constants import SEARCH_SCOPE_ORDER
from .formatting import esc

# 公共样式表引用：style.css 提供默认 :root，/theme.css 按当前主题动态覆盖（必须在其后加载）
STYLE_LINKS = ('<link rel="stylesheet" href="/static/style.css">\n'
               '<link rel="stylesheet" href="/theme.css">')


# --------------------------------------------------------------------------
# 顶部导航 / 搜索栏 / 页脚
# --------------------------------------------------------------------------
def _nav(active_type=None, q="", scope="video", active="tags", ctx: "ViewContext | None" = None) -> str:
    # 可配置项目来自用户库 site_settings（默认「清单」）；「设置」固定在最右侧
    active_href = {"lists": "/lists", "setting": "/setting", "tags": "/tags"}.get(active or "")
    if ctx is None:
        ctx = default_context()
    nav_items = ctx.nav_items
    parts = []
    for it in nav_items:
        href = it.get("href") or "/"
        label = it.get("label") or href
        is_active = active_href is not None and (
            href == active_href or href.startswith(active_href + "/"))
        cls = "navbar-item is-active" if is_active else "navbar-item"
        parts.append(f'<a class="{cls}" href="{esc(href)}">{esc(label)}</a>')
    items_html = ("\n      ".join(parts))
    setting_cls = "navbar-item is-active" if active == "setting" else "navbar-item"
    return f"""
<nav class="navbar is-black main-nav" role="navigation" aria-label="main navigation">
  <div class="navbar-inner">
    <a class="navbar-brand" href="/tags" aria-label="JavDB 本地库"><span class="logo-jav">AV</span><span class="logo-db">Book</span></a>
    <div class="navbar-menu">
      {items_html}
    </div>
    <div class="navbar-end">
      <a class="{setting_cls}" href="/setting">设置</a>
    </div>
  </div>
</nav>"""

def _search_bar(q="", scope="video") -> str:
    opts = []
    for key in SEARCH_SCOPE_ORDER:
        label = filtering.SCOPES.get(key)
        if not label:
            continue
        sel = " selected" if key == scope else ""
        opts.append(f'<option value="{esc(key)}"{sel}>{esc(label)}</option>')
    return f"""
<div id="search-bar-container" class="search-bar-container">
  <div class="search-bar-wrap">
    <form class="search-panel" action="/search" method="get">
      <div class="control search-type">
        <select name="scope" aria-label="搜寻类型">{''.join(opts)}</select>
      </div>
      <div class="control search-input">
        <input type="text" name="q" value="{esc(q)}" placeholder="输入影片番号，演员名等关键字进行检索" autocomplete="off">
      </div>
      <div class="control search-submit">
        <button type="submit">检索</button>
      </div>
    </form>
  </div>
</div>"""

def _footer(ctx: "ViewContext | None" = None) -> str:
    if ctx is None:
        ctx = default_context()
    return f"""
<nav id="footer" class="navbar is-dark is-fluid">
  <div class="navbar-start">
    <span class="navbar-item has-text-white-bis">JavDB 本地数据展示站</span>
    <span class="navbar-item has-text-white-bis">数据来源 <code>{esc(ctx.db_name)}</code></span>
  </div>
  <div class="navbar-end">
    <span class="navbar-item has-text-white-bis">本地库只读展示</span>
  </div>
</nav>"""
