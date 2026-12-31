"""纯常量定义（不依赖 db / userdb / sqlite3，供数据层、视图层、服务层共同引用）。"""
from __future__ import annotations
from urllib.parse import urlencode

TYPE_NAMES = {0: "有码", 1: "无码", 2: "欧美", 3: "FC2", 4: "动漫"}

DEFAULT_PER_PAGE = 40
TARGET_BASE_DEFAULT = "https://javdb.com"

# 排序键 → 游标 keyset 分页用到的影片字段（与 SORTS 的排序列一一对应）
CURSOR_SORT_FIELDS = {
    "date": "release_date",
    "magnets": "magnets_latest_at",
    "score": "score",
    "want": "want_watch_count",
    "watched": "watched_count",
    "reviews": "reviews_count",
    "duration": "duration",
}

# LTX 破解候选规则（集中常量，避免散落硬编码）
LTX_MAGNET_SINCE = "2026-01-01"
LTX_MAGNET_KEYWORD = "LTX"
LTX_TAG_NAME = "LTX破解"
# taxonomy.concept_of 未显式映射时按「同名即同概念」取规范名作为 concept_id
LTX_CONCEPT_ID = LTX_TAG_NAME
# 旧版默认工具栏写死值（仅作兼容导出保留；默认链接现由 default_ltx_toolbar_href 动态解析）
LTX_DEFAULT_PANEL_PARAM = "c7"
LTX_DEFAULT_PANEL_VALUE = "390"


def default_ltx_toolbar_href() -> str:
    """按面板规范标签名（LTX_TAG_NAME）动态解析默认工具栏链接。

    源站调整标签数值 ID 或面板维度（param）时只需更新 taxonomy/panels.toml，
    默认链接自动跟随解析；标签不在面板时回退 /tags?tag=<规范名>。
    """
    from avbook import taxonomy  # 延迟导入，保持常量模块本身轻量且无数据层依赖
    try:
        for t in sorted(taxonomy.PANELS):
            for param, value, _label, tag in taxonomy.tag_items(t):
                if tag == LTX_TAG_NAME:
                    return "/tags?" + urlencode({param: value})
    except (KeyError, TypeError, ValueError):
        pass
    return "/tags?" + urlencode({"tag": LTX_TAG_NAME})


def default_toolbar_items() -> tuple:
    """当前默认工具栏快捷按钮（每次按最新 taxonomy 动态生成）。"""
    return ({"label": LTX_TAG_NAME, "href": default_ltx_toolbar_href()},)


# 顶部导航栏（navbar-inner）可配置项目：label + href；未配置时使用默认「清单」
NAVBAR_LABEL_MAX = 20
NAVBAR_HREF_MAX = 200
NAVBAR_MAX_ITEMS = 12
NAVBAR_DEFAULT_ITEMS = ({"label": "清单", "href": "/lists"},)
# 列表工具栏最左侧快捷按钮（可配置）：label + href
TOOLBAR_LABEL_MAX = 20
TOOLBAR_HREF_MAX = 200
TOOLBAR_MAX_ITEMS = 12
TOOLBAR_DEFAULT_ITEMS = default_toolbar_items()

# --------------------------------------------------------------------------
# 筛选 / 排序相关的 SQL 映射（语义 filter key，不依赖中文 label）
# --------------------------------------------------------------------------
# 目标站搜索/实体页筛选 tabs 参数 f → SQL 条件（影片 / 可播放 / 单体作品 / 含磁链 / 字幕 / 预览图）
# 单体作品走跨类型概念（见 db/filters.build_where），其余为影片标量条件。
TAB_FILTERS = {
    "playable": ("可播放", "m.can_play=1"),
    "single": ("单体作品", ""),
    "download": ("含磁链", "m.magnets_count>0"),
    "cnsub": ("字幕", "m.has_cnsub=1"),
    "preview": ("预览图", "m.has_preview_images=1"),
}

# 目标站演员页分类筛选参数 t：p/k/s/d/l/c 为基础筛选，其余为有码（panel 0）分类标签值
ACTOR_T_FLAGS = {
    "p": ("可播放", "m.can_play=1"),
    "k": ("LTX破解可播放", ""),
    "s": ("单体作品", ""),
    "d": ("含磁链", "m.magnets_count>0"),
    "l": ("含LTX破解磁链", ""),
    "c": ("含字幕", "m.has_cnsub=1"),
}

BASIC_FILTERS = {
    "playable": ("可播放", "m.can_play=1"),
    "cnsub_playable": ("中字可播放", "m.can_play=1 AND m.has_cnsub=1"),
    "magnets": ("含磁链", "m.magnets_count>0"),
    "cnsub": ("含字幕", "m.has_cnsub=1"),
    "preview_images": ("含预览图", "m.has_preview_images=1"),
    "preview_video": ("含预览视频", "m.has_preview_video=1"),
}

# 注意：用 +m.duration 避免 SQLite 选 (type,duration) 索引后再全量排序；
# 改为走 (type, release_date DESC) 索引按时序扫描，LIMIT 提前终止（0~30ms）。
DURATIONS = {
    "lt45": ("45分钟以内", "m.duration>0 AND +m.duration<=45"),
    "45_90": ("45-90分钟", "+m.duration>45 AND +m.duration<=90"),
    "90_120": ("90-120分钟", "+m.duration>90 AND +m.duration<=120"),
    "gt120": ("120分钟以上", "+m.duration>120"),
}

# 「基本」筛选 c10 的语义 filter key → SQL 条件（key 来自 panels.toml 的 filter 字段，绝不看中文 label）
BASIC_FILTER_SQL = {
    "playable": "m.can_play=1",
    "cnsub_playable": "(m.can_play=1 AND m.has_cnsub=1)",
    "magnets": "m.magnets_count>0",
    "cnsub": "m.has_cnsub=1",
    "preview_images": "m.has_preview_images=1",
    "preview_video": "m.has_preview_video=1",
}

# c10 中属于跨类型标签概念的语义 key → concept_id
BASIC_FILTER_CONCEPTS = {
    "ltx_playable": LTX_CONCEPT_ID,
    "single": "单体作品",
}

# 最小组计数低于该阈值时直接走标签交集；高于阈值先走按日期早停扫描，
# 扫描超预算（说明组合稀疏）再回退交集，避免宽泛标签组合出现长尾慢查询。
_MULTI_TAG_SELECTIVE_MAX = 50000
_MULTI_TAG_BUDGET_SEC = 0.035
_MULTI_TAG_PROGRESS_STEPS = 20000
