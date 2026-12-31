"""
纯视图 UI 常量（导航类型、筛选 tabs、排序按钮、SVG 图标等）。
"""
from __future__ import annotations
from avbook import filtering


NAV_TYPES = [(0, "有码"), (1, "无码"), (2, "欧美"), (3, "FC2"), (4, "动漫")]

TYPE_KIND = {0: "", 1: "uncensored", 2: "western", 3: "fc2", 4: "anime"}

KIND_TYPE = {"": 0, "uncensored": 1, "western": 2, "fc2": 3, "anime": 4}

SEARCH_SCOPE_ORDER = ["video", "actor", "series", "maker", "director", "number"]

ENTITY_FILTERS = {"playable", "single", "download", "cnsub", "preview"}

SEARCH_F_TO_SCOPE = {"actor": "actor", "maker": "maker", "director": "director",
                     "series": "series", "code": "number"}

SEARCH_SCOPE_TO_F = {v: k for k, v in SEARCH_F_TO_SCOPE.items()}

SEARCH_SORT_BUTTONS = [("relevance", "按相关度排序"), ("date", "按发布日期排序"),
                       ("magnets", "磁力更新（新→旧）")]

ENTITY_SORT_BUTTONS = [("date", "发布日期倒序"), ("score", "评分倒序"),
                       ("reviews", "热度倒序"), ("want", "想看人数倒序"),
                       ("watched", "看过人数倒序"), ("magnets", "磁力更新（新→旧）")]

ACTOR_BASIC_TABS = [("p", "可播放"), ("k", "LTX破解可播放"), ("s", "单体作品"),
                    ("d", "含磁链"), ("l", "含LTX破解磁链"), ("c", "含字幕")]

CHEV_SVG = ('<svg viewBox="0 0 16 16" width="9" height="9" fill="none" stroke="currentColor" '
            'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<path d="M3 6l5 5 5-5"/></svg>')

LEGACY_BASIC = filtering.LEGACY_BASIC

LEGACY_DUR = filtering.LEGACY_DUR
