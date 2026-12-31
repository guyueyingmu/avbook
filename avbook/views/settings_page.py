"""
站点设置页模板（导航栏/工具栏快捷按钮/我喜欢的标签编辑）。
"""
from __future__ import annotations
from typing import Mapping
from avbook.constants import NAVBAR_HREF_MAX, NAVBAR_LABEL_MAX, TOOLBAR_HREF_MAX, TOOLBAR_LABEL_MAX
from .context import ViewContext, default_context
from .formatting import esc
from .layout import STYLE_LINKS, _footer, _nav


# --------------------------------------------------------------------------
# 站点设置页
# --------------------------------------------------------------------------
def _link_edit_row_html(prefix: str, it: "dict | None" = None, *,
                        label_max: int, href_max: int,
                        label_placeholder: str, href_placeholder: str) -> str:
    label = esc((it or {}).get("label") or "")
    href = esc((it or {}).get("href") or "")
    return f"""
        <div class="nav-edit-row" data-{prefix}-row>
          <input class="nav-edit-input nav-edit-label" type="text" maxlength="{label_max}" placeholder="{esc(label_placeholder)}" value="{label}" aria-label="按钮文字">
          <input class="nav-edit-input nav-edit-href" type="text" maxlength="{href_max}" placeholder="{esc(href_placeholder)}" value="{href}" aria-label="链接">
          <button type="button" class="nav-edit-del" data-{prefix}-delete title="删除此项">删除</button>
        </div>"""

def _fav_tag_chip_html(it: dict, names: "Mapping[str, str] | None" = None) -> str:
    """设置页已选喜欢标签的 chip（红色字体，右侧 × 直接移除）。"""
    tid = str(it.get("tag_id") or "")
    label = (names or {}).get(tid) or str(it.get("tag_name") or "") or tid
    return (f'<span class="tag is-favorite fav-tag-chip" data-fav-tag-id="{esc(tid)}">'
            f'{esc(label)}<button type="button" class="delete is-small" data-fav-tag-remove '
            f'aria-label="移除 {esc(label)}" title="移除"></button></span>')

def _fav_tag_modal(categories: "list[dict] | None") -> str:
    """设置页「我喜欢的标签」编辑弹窗：参考详情页编辑标签，按类别 + 面板分组列出可勾选标签。"""
    groups = []
    for cat in categories or []:
        items = []
        for t in cat.get("tags") or []:
            checked = bool(t.get("checked"))
            items.append(
                f'<label class="tag-check" data-tag-label>'
                f'<input type="checkbox" data-tag-cb data-tag-id="{esc(t["tag_id"])}"'
                f'{" checked" if checked else ""}>'
                f'<span>{esc(t.get("label") or t.get("tag_id") or "")}</span></label>')
        groups.append(
            f'<div class="tag-modal-cat" data-tag-cat>'
            f'<div class="tag-modal-cat-title">{esc(cat.get("label") or "")}</div>'
            f'<div class="tag-modal-tags">{"".join(items)}</div></div>')
    return f"""
<div class="tag-modal" id="fav-tag-modal" aria-hidden="true">
  <div class="tag-modal-box" role="dialog" aria-modal="true" aria-labelledby="fav-tag-modal-title">
    <div class="tag-modal-head">
      <strong id="fav-tag-modal-title">编辑我喜欢的标签</strong>
      <button type="button" class="tag-modal-close" data-fav-tag-modal-close aria-label="关闭">×</button>
    </div>
    <div class="tag-modal-toolbar">
      <input type="search" class="tag-modal-search" placeholder="搜索标签…" autocomplete="off" data-tag-search>
      <span class="tag-modal-hint">勾选＝加入我喜欢的标签；列表页筛选面板中这些标签显示为红色字体。保存后刷新页面生效。</span>
    </div>
    <div class="tag-modal-body" data-tag-modal-body>
      {''.join(groups)}
      <div class="tag-modal-empty" hidden>没有符合的标签</div>
    </div>
    <div class="tag-modal-foot">
      <span class="tag-modal-spacer"></span>
      <button type="button" class="nav-edit-btn" data-fav-tag-modal-close>取消</button>
      <button type="button" class="nav-edit-btn primary" data-fav-tag-save>保存</button>
    </div>
  </div>
</div>"""

# 设置页可自定义的 3 个颜色键（顺序与中文标签；默认值与预设标签由 services/theme.py 的 payload 下发）
_THEME_COLOR_FIELDS = (
    ("primary", "主色"),
    ("bg", "页面背景"),
    ("card", "卡片背景"),
)


def _theme_editor_html(theme: "dict | None") -> str:
    """设置页「主题外观」卡片：预设单选 + 主色/背景/卡片 3 个常用色自定义。"""
    theme = theme or {}
    cur_preset = str(theme.get("preset") or "default")
    overrides = theme.get("overrides") or {}
    effective = theme.get("effective") or {}
    effective_hex = theme.get("effective_hex") or {}
    source = str(theme.get("source") or "config")
    config_preset = str(theme.get("config_preset") or "default")
    presets = list(theme.get("presets") or [])
    preset_opts = "".join(
        f'<label class="theme-preset-option">'
        f'<input type="radio" name="theme-preset" value="{esc(p.get("id") or "")}"'
        f'{" checked" if (p.get("id") or "") == cur_preset else ""}>'
        f'<span class="theme-preset-name">{esc(p.get("label") or p.get("id") or "")}</span></label>'
        for p in presets)
    rows = []
    for key, label in _THEME_COLOR_FIELDS:
        cur = str(overrides.get(key) or "")
        eff = str(effective.get(key) or "")
        picker = str(effective_hex.get(key) or "#000000")
        placeholder = f"跟随预设（当前 {eff}）" if eff else "跟随预设"
        rows.append(
            f'<div class="theme-color-row" data-theme-color-row="{key}">'
            f'<span class="theme-color-label">{label}</span>'
            f'<input type="color" class="theme-color-picker" data-theme-color-picker value="{picker}" '
            f'aria-label="{label}取色器">'
            f'<input type="text" class="theme-color-text" data-theme-color-text maxlength="40" '
            f'value="{esc(cur)}" placeholder="{esc(placeholder)}" aria-label="{label}颜色值">'
            f'</div>')
    if source == "userdb":
        source_text = "当前来源：站点设置（已覆盖 config.toml 的 [theme]）"
        reset_disabled = ""
    else:
        source_text = f"当前来源：config.toml（preset={config_preset}）"
        reset_disabled = " disabled"
    return f"""
      <div class="setting-card" data-theme-editor>
        <div class="setting-card-head">
          <strong>主题外观</strong>
          <span class="setting-hint">选择预设主题，并可自定义主色 / 页面背景 / 卡片背景 3 个常用颜色（留空则跟随预设）。保存后整页刷新生效；站点设置优先于 config.toml 的 [theme]。「恢复跟随 config.toml」会清除这里的设置。</span>
        </div>
        <div class="theme-presets" data-theme-presets>{preset_opts}</div>
        <div class="theme-colors">{''.join(rows)}</div>
        <div class="theme-source" data-theme-source>{esc(source_text)}</div>
        <div class="nav-edit-actions">
          <button type="button" class="nav-edit-btn primary" data-theme-save>保存</button>
          <button type="button" class="nav-edit-btn" data-theme-reset{reset_disabled}>恢复跟随 config.toml</button>
        </div>
        <div class="nav-edit-note" data-theme-note></div>
      </div>"""


def setting_page(items: "list[dict] | None" = None,
                 toolbar_items: "list[dict] | None" = None,
                 favorite_items: "list[dict] | None" = None,
                 favorite_categories: "list[dict] | None" = None,
                 theme: "dict | None" = None, ctx: "ViewContext | None" = None) -> str:
    """站点设置页 /setting：主题外观、导航栏项目、列表工具栏快捷按钮、我喜欢的标签。"""
    if ctx is None:
        ctx = default_context()
    items = list(items or [])
    rows = "".join(_link_edit_row_html(
        "navbar", it, label_max=NAVBAR_LABEL_MAX, href_max=NAVBAR_HREF_MAX,
        label_placeholder="标签名称（如：清单）", href_placeholder="链接（如：/lists 或 https://...）")
        for it in items)
    empty_hidden = " hidden" if items else ""
    tpl_row = _link_edit_row_html(
        "navbar", None, label_max=NAVBAR_LABEL_MAX, href_max=NAVBAR_HREF_MAX,
        label_placeholder="标签名称（如：清单）", href_placeholder="链接（如：/lists 或 https://...）")
    toolbar_items = list(toolbar_items or [])
    trows = "".join(_link_edit_row_html(
        "toolbar", it, label_max=TOOLBAR_LABEL_MAX, href_max=TOOLBAR_HREF_MAX,
        label_placeholder="按钮文字（如：LTX破解）", href_placeholder="链接（如：/tags?c7=390 或 https://...）")
        for it in toolbar_items)
    tempty_hidden = " hidden" if toolbar_items else ""
    ttpl_row = _link_edit_row_html(
        "toolbar", None, label_max=TOOLBAR_LABEL_MAX, href_max=TOOLBAR_HREF_MAX,
        label_placeholder="按钮文字（如：LTX破解）", href_placeholder="链接（如：/tags?c7=390 或 https://...）")
    favorite_items = list(favorite_items or [])
    fav_names = ctx.tag_id_to_name
    fav_chips = "".join(_fav_tag_chip_html(it, fav_names) for it in favorite_items)
    fav_empty_hidden = " hidden" if favorite_items else ""
    fav_modal = _fav_tag_modal(favorite_categories)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>设置 | JavDB 成人影片数据库</title>
{STYLE_LINKS}
<link rel="icon" href="/static/favicon.ico" sizes="any">
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
</head>
<body>
{_nav(None, active="setting", ctx=ctx)}
<section class="section">
  <div class="container">
    <h3 class="title main-title">站点设置</h3>
    <div class="setting-page">
      {_theme_editor_html(theme)}
      <div class="setting-card" data-navbar-editor>
        <div class="setting-card-head">
          <strong>导航栏项目</strong>
          <span class="setting-hint">管理顶部导航栏（navbar-inner）里的 navbar-item：可新增、修改、删除，保存后刷新页面生效。「设置」按钮固定在最右侧，不在编辑范围内。链接需以 / 开头（站内路径，如 /lists、/tags）或 http(s):// 开头。</span>
        </div>
        <div class="nav-edit-list" data-navbar-list>{rows}
        </div>
        <div class="nav-edit-empty" data-navbar-empty{empty_hidden}>还没有导航项目，点下面的「新增项目」添加。</div>
        <div class="nav-edit-actions">
          <button type="button" class="nav-edit-btn" data-navbar-add>＋ 新增项目</button>
          <button type="button" class="nav-edit-btn primary" data-navbar-save>保存</button>
        </div>
        <div class="nav-edit-note" data-navbar-note></div>
        <template data-navbar-tpl>{tpl_row}
        </template>
      </div>
      <div class="setting-card" data-toolbar-editor>
        <div class="setting-card-head">
          <strong>列表工具栏快捷按钮</strong>
          <span class="setting-hint">管理列表页「排序」同一行最左侧的快捷按钮：可新增、修改、删除，保存后刷新页面生效。全部删除后该位置不显示按钮。链接需以 / 开头（站内路径，如 /tags?c7=390）或 http(s):// 开头。</span>
        </div>
        <div class="nav-edit-list" data-toolbar-list>{trows}
        </div>
        <div class="nav-edit-empty" data-toolbar-empty{tempty_hidden}>还没有快捷按钮，点下面的「新增按钮」添加。</div>
        <div class="nav-edit-actions">
          <button type="button" class="nav-edit-btn" data-toolbar-add>＋ 新增按钮</button>
          <button type="button" class="nav-edit-btn primary" data-toolbar-save>保存</button>
        </div>
        <div class="nav-edit-note" data-toolbar-note></div>
        <template data-toolbar-tpl>{ttpl_row}
        </template>
      </div>
      <div class="setting-card" data-fav-tags-editor>
        <div class="setting-card-head">
          <strong>我喜欢的标签</strong>
          <span class="setting-hint">维护「我喜欢的标签」列表：列表页筛选面板中，这些标签会显示为红色字体。点「编辑喜欢的标签」按类别勾选/取消（支持搜索），也可以点标签右侧 × 直接移除。</span>
        </div>
        <div class="fav-tag-chips" data-fav-tag-list>{fav_chips}</div>
        <div class="nav-edit-empty" data-fav-tag-empty{fav_empty_hidden}>还没有喜欢的标签，点下面的「编辑喜欢的标签」添加。</div>
        <div class="nav-edit-actions">
          <button type="button" class="nav-edit-btn" data-fav-tag-open>＋ 编辑喜欢的标签</button>
        </div>
      </div>
    </div>
  </div>
</section>
{_footer(ctx=ctx)}
{fav_modal}
<script src="/static/core.js"></script>
<script src="/static/settings.js"></script>
</body>
</html>"""
