#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""演员页类型面板与 LTX 候选页 HTTP 测试。"""
from __future__ import annotations

import sys
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook import filter_url  # noqa: E402
from avbook.db.listing import norm_ltx_since  # noqa: E402
from support import TempDbCase  # noqa: E402
from support import make_spec  # noqa: E402

import importlib as _importlib  # noqa: E402
vdetail = _importlib.import_module("avbook.views.detail_page")
vlist = _importlib.import_module("avbook.views.list_page")
vlists = _importlib.import_module("avbook.views.lists_page")


class FixturePageHttpTests(TempDbCase):
    fixture = True

    def test_ltx_candidates_page(self):
            con = sqlite3.connect(str(self.db_path))
            try:
                con.execute(
                    "INSERT INTO tags (tag_id, type, name, movie_count) VALUES ('t0:LTX破解', 0, 'LTX破解', 1)")
                con.executemany(
                    "INSERT INTO magnets (movie_id, seq, type, name, created_at, source) "
                    "VALUES (?, ?, 'magnet', ?, ?, 'app')",
                    [
                        ("abc123", 1, "ABC-123_LTX.mp4", "2026-12-10"),       # 命中
                        ("abc123", 2, "abc-123_ltx_60fps.mp4", "2026-12-11"), # 大小写不敏感也命中
                    ])
                # 带「LTX破解」标签的影片：应排除
                con.execute(
                    "INSERT INTO movies (id, number, title, type, release_date) "
                    "VALUES ('ltx001', 'LTX-001', '已标LTX', 0, '2026-12-20')")
                con.execute(
                    "INSERT INTO magnets (movie_id, seq, type, name, created_at, source) "
                    "VALUES ('ltx001', 1, 'magnet', 'LTX-001_LTX.mp4', '2026-12-20', 'app')")
                con.execute("INSERT INTO movie_tags (movie_id, tag_id) VALUES ('ltx001', 't0:LTX破解')")
                # created_at 恰好等于边界（严格大于，应排除）
                con.execute(
                    "INSERT INTO movies (id, number, title, type, release_date) "
                    "VALUES ('old001', 'OLD-001', '旧磁力', 0, '2026-12-19')")
                con.execute(
                    "INSERT INTO magnets (movie_id, seq, type, name, created_at, source) "
                    "VALUES ('old001', 1, 'magnet', 'OLD-001_LTX.mp4', '2026-01-01', 'app')")
                # 较新的磁力：用于验证 since 可调
                con.execute(
                    "INSERT INTO movies (id, number, title, type, release_date) "
                    "VALUES ('new001', 'NEW-001', '新磁力', 0, '2026-12-21')")
                con.execute(
                    "INSERT INTO magnets (movie_id, seq, type, name, created_at, source) "
                    "VALUES ('new001', 1, 'magnet', 'NEW-001_LTX.mp4', '2026-12-20', 'app')")
                con.commit()
            finally:
                con.close()
            res = self.repo.query_ltx_candidates(page=1)
            self.assertEqual([m["id"] for m in res["items"]], ["new001", "abc123"])
            self.assertEqual(res["since"], "2026-01-01")
            self.assertFalse(res["has_next"])
            html = vlist.ltx_page(res, ctx=self.view_ctx())
            self.assertIn("ABC-123", html)
            self.assertIn("NEW-001", html)
            self.assertNotIn("LTX-001", html)
            self.assertNotIn("OLD-001", html)
            self.assertIn('type="date"', html)
            self.assertIn('value="2026-01-01"', html)
            # since 可调：晚于 abc123 的磁力日期则只剩 new001
            res2 = self.repo.query_ltx_candidates(page=1, since="2026-12-12")
            self.assertEqual([m["id"] for m in res2["items"]], ["new001"])
            self.assertEqual(res2["since"], "2026-12-12")
            html2 = vlist.ltx_page(res2, ctx=self.view_ctx())
            self.assertIn('value="2026-12-12"', html2)
            # 非法日期回退默认
            self.assertEqual(norm_ltx_since("2026-13-40"), "2026-01-01")
            self.assertEqual(norm_ltx_since("not-a-date"), "2026-01-01")
            self.assertEqual(self.repo.query_ltx_candidates(since="2026-13-40")["since"], "2026-01-01")
            # 分页链接保留 since
            pag = vlists._simple_pagination(2, True, "/ltx", {"since": "2026-12-12"})
            self.assertIn("since=2026-12-12", pag)
            self.assertIn("page=3", pag)

    def test_actor_page_type_panel(self):
            """演员页按 type 参数选择对应类别面板（无码演员不再误用有码 panel 0）。"""
            self.users.ensure_schema()
            con = sqlite3.connect(str(self.db_path))
            try:
                con.executescript("""
    INSERT INTO actors (actor_id, name, gender, avatar_url) VALUES ('uact01', '无码演员', 0, '');
    INSERT INTO actors (actor_id, name, gender, avatar_url) VALUES ('uact02', '混合演员', 0, '');
    INSERT INTO movies (id, number, title, type, release_date) VALUES ('unc001', 'UNC-001', '无码影片', 1, '2025-02-01');
    INSERT INTO movie_actors (movie_id, actor_id, seq) VALUES ('unc001', 'uact01', 0);
    INSERT INTO movie_actors (movie_id, actor_id, seq) VALUES ('abc123', 'uact02', 0);
    INSERT INTO movie_actors (movie_id, actor_id, seq) VALUES ('unc001', 'uact02', 1);
    INSERT INTO movie_tags (movie_id, tag_id) VALUES ('unc001', 't1:8');
    INSERT INTO tags (tag_id, type, name, movie_count) VALUES ('t1:23', 1, '淫語', 0);
    INSERT INTO panel_items (type, param, value, label, tag_id, sort) VALUES (1, 'c2', '23', '淫語', 't1:23', 99);
    """)
                con.commit()
            finally:
                con.close()

            # 演员类型统计与默认类型推断
            self.assertEqual(self.repo.actor_type_counts("uact01"), {1: 1})
            self.assertEqual(self.repo.actor_primary_type("uact01"), 1)
            self.assertEqual(self.repo.actor_type_counts("uact02"), {0: 1, 1: 1})
            self.assertEqual(self.repo.actor_primary_type("uact02"), 0)
            # server 路由：合法 type 直接用，缺失/非法回退主类型
            self.assertEqual(filter_url.actor_type_arg({"type": "1"}, "uact01", self.repo.actor_primary_type), "1")
            self.assertEqual(filter_url.actor_type_arg({}, "uact01", self.repo.actor_primary_type), "1")
            self.assertEqual(filter_url.actor_type_arg({"type": "bad"}, "uact01", self.repo.actor_primary_type), "1")
            self.assertEqual(filter_url.actor_type_arg({"type": "0"}, "uact01", self.repo.actor_primary_type), "0")

            # 无码演员页：state 带 type=1，面板按 type 1 解析（颜射 value=8），链接保留 type=1
            st = make_spec(self.repo, {"type": "1", "actor_id": "uact01"}, kind="all",
                                   base="/actors/uact01")
            self.assertEqual(st.mtype, 1)
            panel = vlist._actor_tags_panel(
                st, "/actors/uact01", {"actor_id": "uact01", "name": "无码演员"},
                ctx=self.view_ctx(), actor_ctx=self.actor_ctx("uact01", 1))
            self.assertIn("顏射(1)", panel)
            self.assertIn("type=1", panel)
            self.assertIn("t=8", panel)
            self.assertNotIn("type=0", panel)

            # 筛选 t=8 命中无码影片；且列表限定 type=1
            st_t = make_spec(self.repo, {"type": "1", "actor_id": "uact01", "t": "8"},
                                     kind="all", base="/actors/uact01")
            res = self.repo.query_movies(st_t, page=1)
            self.assertEqual([m["id"] for m in res["items"]], ["unc001"])
            # 同一 value 在 type 0 / type 1 面板含义不同：按 type 分别解析
            with self.repo.session() as con:
                from avbook.db.filters import build_where
                ov, cat = self.repo.overrides(), self.repo.catalog()
                g0 = build_where(con, make_spec(self.repo, {"type": "0", "actor_id": "uact01", "t": "23"}, kind="all", base="/actors/uact01"), ov=ov, catalog=cat).meta["tag_groups"]
                g1 = build_where(con, make_spec(self.repo, {"type": "1", "actor_id": "uact01", "t": "23"}, kind="all", base="/actors/uact01"), ov=ov, catalog=cat).meta["tag_groups"]
            self.assertEqual(g0, [["t0:23"]])
            self.assertEqual(g1, [["t1:23"]])

            # 混合类型演员：列表按当前 type 过滤，页头出现类型切换 tabs
            st_mix = make_spec(self.repo, {"type": "0", "actor_id": "uact02"}, kind="all",
                                       base="/actors/uact02")
            res_mix = self.repo.query_movies(st_mix, page=1)
            self.assertEqual([m["id"] for m in res_mix["items"]], ["abc123"])
            page = vlist.list_page(
                st_mix, res_mix, base="/actors/uact02", actor={"actor_id": "uact02", "name": "混合演员"},
                ctx=self.view_ctx(), actor_ctx=self.actor_ctx("uact02", 0))
            self.assertIn("actor-type-tabs", page)
            self.assertIn('/actors/uact02?type=0', page)
            self.assertIn('/actors/uact02?type=1', page)

            # 详情页演员链接带上影片 type
            movie = self.repo.get_movie("unc001")
            dp = vdetail.detail_page("unc001", {
                "movie": movie, "actors": [{"actor_id": "uact01", "name": "无码演员", "gender": 0}],
                "tags": [], "magnets": [], "preview_images": [], "mark": {}, "user_lists": []}, ctx=self.view_ctx())
            self.assertIn('href="/actors/uact01?type=1"', dp)

