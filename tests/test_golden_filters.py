#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""筛选/分页外部行为 Golden 快照测试。

只通过 HTTP 请求比较外部可观测行为（状态码、Set-Cookie、列表影片顺序、
点「下一页」后的影片顺序、页码链接形式），不依赖内部函数签名。
更新快照：set UPDATE_GOLDEN=1 后运行本模块（仅限确认预期行为变化时）。
"""
from __future__ import annotations

import html
import json
import os
import re
import unittest
import urllib.parse
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import HttpFixtureCase, build_rich_fixture_db  # noqa: E402

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_urls.json"

# (名称, 请求路径, 可选 Cookie)
CASES = [
    ("root_default", "/", None),
    ("tags_default", "/tags", None),
    ("legacy_type1", "/?type=1", None),
    ("tags_uncensored", "/tags/uncensored", None),
    ("tags_western", "/tags/western?c10=2", None),
    ("tags_fc2_c10", "/tags/fc2?c10=1,3", None),
    ("tags_anime_c10_download", "/tags/anime?c10=1", None),
    ("type0_c10_explicit", "/tags?c10=1,2", None),
    ("type0_c10_clear", "/tags?c10=", None),
    ("type0_c10_cookie", "/tags", "javdb_basic=7,2"),
    ("type0_c10_cookie_clear", "/tags?c1=23", "javdb_basic="),
    ("type0_legacy_basic", "/tags?basic=playable", None),
    ("type0_c1_single", "/tags?c1=23", None),
    ("type0_c1_multi_values", "/tags?c1=23,51", None),
    ("type0_cross_param", "/tags?c1=23&c4=17", None),
    ("type0_multi_same_cat", "/tags?c1=23&c1=51", None),  # 兼容：取最后一个值
    ("type1_c1_ignored", "/tags/uncensored?c1=23", None),
    ("type1_c2_c5", "/tags/uncensored?c2=6&c5=117", None),
    ("type2_c0_c6", "/tags/western?c0=40&c6=19", None),
    ("type4_c0_c1", "/tags/anime?c0=1&c1=26", None),
    ("exclude_simple", "/tags?c1=23&ex=%E5%B7%A8%E4%B9%B3", None),
    ("exclude_conflicts_with_include", "/tags?c1=23,51&ex=%E6%B7%AB%E4%B9%B1%E7%9C%9F%E5%AE%9E", None),
    ("tag_by_name", "/tags?tag=%E5%B7%A8%E4%B9%B3", None),
    ("tag_by_unknown_name", "/tags?tag=%E4%B8%8D%E5%AD%98%E5%9C%A8%E7%9A%84%E6%A0%87%E7%AD%BExyz", None),
    ("year_c11", "/tags?c11=2024", None),
    ("duration_c9", "/tags?c9=45-90", None),
    ("legacy_year_duration", "/tags?year=2023&duration=lt45", None),
    ("sort_score", "/tags?sort=score", None),
    ("sort_magnets", "/tags?sort=magnets", None),
    ("sort_type_1", "/tags?sort_type=1", None),
    ("sort_type_over_sort", "/tags?sort=score&sort_type=3", None),
    ("lm_small_and_cookie", "/tags?lm=v", None),
    ("lm_cookie", "/tags", "javdb_lm=v"),
    ("page2_direct", "/tags?page=2", None),
    ("page3_direct", "/tags?page=3", None),
    ("lastpage_jump", "/tags?c10=1&lastpage=1", None),
    ("search_video", "/search?q=测试标题", None),
    ("search_number", "/search?q=NUM0&scope=number", None),
    ("search_actor", "/search?q=演员01&scope=actor", None),
    ("search_maker", "/search?q=maker名01&scope=maker", None),
    ("search_f_download", "/search?q=NUM&f=download", None),
    ("search_f_single", "/search?q=NUM&f=single", None),
    ("search_f_list", "/search?q=NUM&f=list", None),
    ("search_c1_ignored", "/search?q=测试&c1=23&tag=%E5%B7%A8%E4%B9%B3&ex=%E8%87%AD", None),
    ("search_no_q_redirect", "/search", None),
    ("actor_no_type", "/actors/act01", None),
    ("actor_type1", "/actors/act01?type=1", None),
    ("actor_legacy_path", "/actor/act01", None),
    ("actor_t_flag", "/actors/act01?type=0&t=k", None),
    ("actor_t_single", "/actors/act01?type=0&t=s", None),
    ("actor_t_tag", "/actors/act01?type=0&t=23", None),
    ("actor_ex", "/actors/act01?type=0&ex=%E5%B7%A8%E4%B9%B3", None),
    ("entity_director", "/directors/di01", None),
    ("entity_maker_download", "/makers/ma01?f=download", None),
    ("entity_publisher", "/publishers/pu02", None),
    ("entity_series_single", "/series/se03?f=single", None),
    ("entity_video_code", "/video_codes/NUM0", None),
    ("unknown_tags_kind_404", "/tags/not-a-kind", None),
    ("status_api", "/api/status", None),
    ("not_found_page", "/v/nonexist123", None),
]

_MOVIE_LINK_RE = re.compile(r'<a href="/v/([^"]+)" class="box"')
_NEXT_RE = re.compile(r'<a rel="next"[^>]*href="([^"]+)"')


def _strip_cursor(url: str) -> str:
    sp = urllib.parse.urlsplit(html.unescape(url))
    qs = urllib.parse.parse_qsl(sp.query, keep_blank_values=True)
    kept = [(k, v) for k, v in qs if k != "cursor"]
    return urllib.parse.urlunsplit((sp.scheme, sp.netloc, sp.path,
                                   urllib.parse.urlencode(kept), sp.fragment))


class GoldenFilterBehaviorTests(HttpFixtureCase):
    fixture_builder = staticmethod(build_rich_fixture_db)
    init_user_db = True

    def _snapshot_one(self, path: str, cookie: str | None) -> dict:
        status, headers, body = self.request(path, cookie=cookie, follow=False)
        out = {"status": status}
        set_cookies = headers.get_all("Set-Cookie") if headers else None
        if set_cookies:
            out["set_cookie"] = sorted(set_cookies)
        if status in (301, 302):
            out["location"] = headers.get("Location")
            return out
        if status != 200:
            return out
        ids = _MOVIE_LINK_RE.findall(body or "")
        out["ids"] = ids
        # 分页链接中剔除游标后的 URL 形态（验证 list_url 参数生成顺序与兼容参数）
        page_links = []
        for m in re.finditer(r'<ul class="pagination-list">(.*?)</ul>', body or "", re.S):
            for href in re.findall(r'href="([^"]+)"', m.group(1)):
                page_links.append(_strip_cursor(href))
        out["page_links"] = page_links
        # 跟随「下一页」（含 cursor 游标）验证 keyset 翻页结果序列
        m_next = _NEXT_RE.search(body or "")
        if m_next:
            next_url = html.unescape(m_next.group(1))
            st2, _h2, b2 = self.request(next_url, cookie=cookie)
            out["next_status"] = st2
            out["next_ids"] = _MOVIE_LINK_RE.findall(b2 or "")
        return out

    def _collect_all(self) -> dict:
        return {name: self._snapshot_one(path, cookie) for name, path, cookie in CASES}

    def test_matches_golden_snapshot(self):
        current = self._collect_all()
        if os.environ.get("UPDATE_GOLDEN") == "1":
            GOLDEN_PATH.write_text(
                json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            self.skipTest("已更新 golden_urls.json")
        self.assertTrue(GOLDEN_PATH.exists(), "golden_urls.json 不存在，请先用 UPDATE_GOLDEN=1 生成")
        expected = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
        diffs = []
        for key in sorted(set(expected) | set(current)):
            if expected.get(key) != current.get(key):
                diffs.append(f"[{key}]\n  expected={json.dumps(expected.get(key), ensure_ascii=False)}\n"
                             f"  actual  ={json.dumps(current.get(key), ensure_ascii=False)}")
        self.assertEqual(diffs, [], "\n".join(diffs[:15]))


if __name__ == "__main__":
    unittest.main()
