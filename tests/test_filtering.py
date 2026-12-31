#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FilterSpec 纯模型、语义 basic filter（去中文 label）与跨入口一致性测试。"""
from __future__ import annotations

import sys
import urllib.parse
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import HttpFixtureCase  # noqa: E402

from avbook import filter_url, filtering, taxonomy  # noqa: E402
from tools import cache_list_images as cli  # noqa: E402


class FilterSpecTests(HttpFixtureCase):
    fixture_builder = staticmethod(__import__("support").build_rich_fixture_db)
    init_user_db = True

    def test_basic_keys_are_semantic_and_label_independent(self):
        spec, _ = filtering.parse_filter_spec(
            {"c10": "1,4,8"}, kind="", tag_resolver=self.repo.catalog())
        # 只含语义 key，不含中文 label
        self.assertEqual(set(spec.basic_keys), {"magnets", "single", "ltx_playable"})
        # 把面板中文 label 临时改成简体，查询结果必须完全不变
        spec_q, _ = filtering.parse_filter_spec({"c10": "1"}, kind="", tag_resolver=self.repo.catalog())
        before = [m["id"] for m in self.repo.query_movies(spec_q, page=1, per_page=100)["items"]]
        self.assertTrue(before)
        saved_labels = []
        for c in taxonomy.PANELS[0]["categories"]:
            if c["kind"] == "basic":
                for it in c["items"]:
                    saved_labels.append((it, it["label"]))
                    it["label"] = str(it["label"]).replace("鏈", "链").replace("單體", "单体")
        try:
            after = [m["id"] for m in self.repo.query_movies(spec_q, page=1, per_page=100)["items"]]
            self.assertEqual(before, after)
            # 页面 c10 的 UI 值仍能正确映射回来
            self.assertEqual(spec.basic_values(), ["1", "4", "8"])
        finally:
            for it, lbl in saved_labels:
                it["label"] = lbl

    def test_anime_c10_download_uses_semantic_magnets(self):
        # 动漫 c10=1 的 label 是「可下載」，映射为语义 key magnets
        spec, _ = filtering.parse_filter_spec({"c10": "1"}, kind="anime", tag_resolver=self.repo.catalog())
        self.assertEqual(spec.basic_keys, ("magnets",))
        self.assertEqual(spec.basic_values(), ["1"])
        ids = [m["id"] for m in self.repo.query_movies(spec, page=1, per_page=100)["items"]]
        self.assertTrue(ids)
        self.assertTrue(all(x.startswith("m4") for x in ids))

    def test_tags_page_ignores_non_whitelisted_params(self):
        """标签列表页只接受白名单参数：maker_id / q / scope 等其它页面参数不得变成筛选条件。"""
        base_args = {"c1": "23", "sort": "score", "lm": "h", "page": "2"}
        clean = filter_url.resolve_list_request(
            "/tags", dict(base_args), tag_resolver=self.repo.catalog(),
            actor_primary_type_fn=self.repo.actor_primary_type, apply_cookie_defaults=False)
        polluted = filter_url.resolve_list_request(
            "/tags", {**base_args, "maker_id": "ma01", "actor_id": "act01", "director_id": "di01",
                      "series_id": "se01", "publisher_id": "pu01", "video_code": "NUM0",
                      "q": "测试", "scope": "actor"},
            tag_resolver=self.repo.catalog(),
            actor_primary_type_fn=self.repo.actor_primary_type, apply_cookie_defaults=False)
        self.assertEqual(polluted.spec, clean.spec)
        self.assertEqual((polluted.spec.maker_id, polluted.spec.director_id, polluted.spec.series_id,
                          polluted.spec.publisher_id, polluted.spec.video_code, polluted.spec.actor_id),
                         ("", "", "", "", "", ""))
        self.assertEqual((polluted.spec.q, polluted.spec.scope), ("", "video"))
        self.assertEqual(polluted.page, 2)
        # 白名单参数照常生效（c1 标签、排序、大封面）
        self.assertEqual(clean.spec.sort, "score")
        self.assertEqual(clean.spec.lm, "h")
        self.assertTrue(clean.spec.c_params.get("c1"))
        # 三个标签列表入口一致（/、/tags、/tags/<kind>）
        for path in ("/", "/tags/uncensored"):
            r = filter_url.resolve_list_request(
                path, {"maker_id": "ma01", "q": "x"}, tag_resolver=self.repo.catalog(),
                actor_primary_type_fn=self.repo.actor_primary_type, apply_cookie_defaults=False)
            self.assertEqual((r.spec.maker_id, r.spec.q), ("", ""), path)

    def test_server_and_cache_tool_use_identical_args(self):
        cases = [
            "/tags?c7=390&page=2",
            "/tags?c7=390",
            "/tags?c1=23,51&c4=17&c10=1,6",
            "/tags/uncensored?c2=6",
            "/search?q=测试&c1=23",
            "/actors/act01?type=0&t=k,23",
            "/makers/ma01?f=download",
            "/tags?c1=23&c10=",
        ]
        for path in cases:
            tool = cli.build_list_state("http://127.0.0.1:8765" + path, self.repo)
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query, keep_blank_values=True)
            r = filter_url.resolve_list_request(
                path.split("?")[0], {k: v[-1] for k, v in qs.items()},
                tag_resolver=self.repo.catalog(), actor_primary_type_fn=self.repo.actor_primary_type)
            self.assertEqual(tool["spec"], r.spec, path)


if __name__ == "__main__":
    unittest.main()
