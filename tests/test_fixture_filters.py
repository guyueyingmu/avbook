#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""夹具库筛选行为测试：标签筛选仅类别页生效、query_movies 标签条件、tag_id v3 与旧覆盖解析。"""
from __future__ import annotations

import unittest
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import TempDbCase, make_spec  # noqa: E402


class FixtureFilterTests(TempDbCase):
    fixture = True

    def test_tag_filters_only_on_per_type_pages(self):
            # 按 type 页面：保留 cN / c10 / tag / ex
            st = make_spec(self.repo, {"type": "0", "c1": "23", "c10": "1", "tag": "淫乱真实"}, kind="")
            self.assertEqual(st.c_params.get("c1"), ("23",))
            self.assertEqual(st.basic_values(), ["1"])
            self.assertEqual(st.tag, "淫乱真实")
            st = make_spec(self.repo, {"type": "0", "c1": "23", "ex": "巨乳"}, kind="")
            self.assertEqual(st.ex_names(self.repo.catalog().tag_id_to_name()), ("巨乳",))
            # 排除优先：同时包含与排除同一标签时，从包含条件中移除
            st = make_spec(self.repo, {"type": "0", "c4": "17", "ex": "巨乳"}, kind="")
            self.assertNotIn("c4", st.c_params)
            self.assertEqual(st.ex_names(self.repo.catalog().tag_id_to_name()), ("巨乳",))
            # type=all（搜索/实体页）：忽略标签类参数
            for extra in ({"c1": "23"}, {"c10": "4"}, {"ex": "巨乳"}, {"tag": "淫乱真实"},
                          {"c9": "lt-45"}, {"c11": "2025"}):
                st = make_spec(self.repo, {"type": "all", "q": "x", **extra}, kind="all", base="/search")
                self.assertEqual(dict(st.c_params), {}, extra)
                self.assertEqual(st.basic_values(), [], extra)
                self.assertEqual(st.ex_tag_ids, (), extra)
                self.assertEqual(st.tag, "", extra)
            # 演员页：t 参数（标签芯片）保留
            st = make_spec(self.repo, {"type": "all", "t": "p,23"}, kind="all", base="/actors/abc123")
            self.assertEqual(st.t_values, ("p", "23"))

    def test_query_movies_tag_filters(self):
            res = self.repo.query_movies(make_spec(self.repo, {"type": "0", "c1": "23"}))
            self.assertEqual([m["id"] for m in res["items"]], ["abc123"])
            # cN 值只在对应类别面板里解释：type1 的 c1=23 找不到 → 空结果
            res = self.repo.query_movies(make_spec(self.repo, {"type": "1", "c1": "23"}))
            self.assertEqual(res["items"], [])
            # 单体作品走跨类型概念桥
            res = self.repo.query_movies(make_spec(self.repo, {"type": "0", "flag": "single"}))
            self.assertEqual([m["id"] for m in res["items"]], ["abc123"])
            # 排除标签
            res = self.repo.query_movies(make_spec(self.repo, {"type": "0", "ex": "淫乱真实"}))
            self.assertEqual(res["items"], [])
            # 标签名按 type 归一：type1 的「颜射」不存在于 t0 影片
            res = self.repo.query_movies(make_spec(self.repo, {"type": "1", "tag": "顏射"}))
            self.assertEqual(res["items"], [])
            # 别名归一后命中本类别标签
            res = self.repo.query_movies(make_spec(self.repo, {"type": "0", "tag": "美尻"}))
            self.assertEqual(res["items"], [])

    def test_tag_identity_v3_aliases_and_overrides(self):
            """schema v3：tag_id = t{type}:{目标站 id}；别名与旧格式覆盖按名字/面板值解析。"""
            con = sqlite3.connect(str(self.db_path))
            try:
                con.execute(
                    "INSERT INTO tag_aliases (type, raw_name, tag_id) VALUES (0, '淫亂真實', 't0:23')")
                con.commit()
            finally:
                con.close()
            self.repo.query_cache.clear()
            # 显示名 / 原始别名 / 直接传 tag_id 均可解析
            self.assertEqual(self.repo.catalog().resolve_tag_id(0, "淫乱真实"), "t0:23")
            self.assertEqual(self.repo.catalog().resolve_tag_id(0, "淫亂真實"), "t0:23")
            self.assertEqual(self.repo.catalog().resolve_tag_id(0, "t0:23"), "t0:23")
            self.assertIsNone(self.repo.catalog().resolve_tag_id(1, "t0:23"))  # 跨 type 不命中
            # 面板项 tag_id 为 t{type}:{value}
            self.assertEqual(self.repo.catalog().panel_value_tag(0, "23"), "t0:23")
            self.assertEqual(self.repo.catalog().panel_item_for_tag(0, "t0:23"), ("c1", "23"))
            self.assertEqual(self.repo.catalog().panel_label_for_tag(0, "t0:23"), "淫亂真實")
            # 旧格式覆盖（t{type}:规范名 / 旧数字面板值）与新格式覆盖统一解析到新 tag_id
            ov = self.repo.resolve_tag_overrides([
                {"tag_id": "t0:淫乱真实", "tag_name": "淫乱真实", "action": "add"},
                {"tag_id": "23", "tag_name": "", "action": "remove"},
                {"tag_id": "t0:99999", "tag_name": "", "action": "add"},
            ], 0)
            self.assertEqual(ov["add"], ["t0:23"])
            self.assertEqual(ov["remove"], ["t0:23"])
            # 详情页标签编辑面板返回新格式 tag_id
            cats = self.repo.detail_tag_categories(0, ["t0:23"], ["t0:23"])
            ids = [t["tag_id"] for c in cats for t in c["tags"]]
            self.assertIn("t0:23", ids)
            self.assertNotIn("t0:淫乱真实", ids)


if __name__ == "__main__":
    unittest.main()
