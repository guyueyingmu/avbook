#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LTX 默认工具栏动态解析与清单总览批量查询（N+1 消除）测试。"""
from __future__ import annotations

import unittest
import copy
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook import constants, filter_url, taxonomy  # noqa: E402
from avbook.services import catalog  # noqa: E402
from avbook.userdb import ENTITY_KINDS  # noqa: E402
from support import TempPathsCase  # noqa: E402


class LtxToolbarDynamicTests(TempPathsCase):
    def test_default_toolbar_follows_panel_value_and_param(self):
        self.users.ensure_schema()
        default = self.users.get_toolbar_buttons()
        self.assertEqual(default, [{"label": constants.LTX_TAG_NAME, "href": "/tags?c7=390"}])
        self.assertEqual(constants.default_ltx_toolbar_href(), "/tags?c7=390")

        # 源站改标签 ID 且移动分类维度（c7 -> c5）时，默认链接按规范标签名自动重解析
        patched = copy.deepcopy(dict(taxonomy.PANELS))
        hit = False
        for cat in patched[0]["categories"]:
            if cat["param"] == "c7":
                cat["param"] = "c5"
            for it in cat["items"]:
                if it.get("tag") == constants.LTX_TAG_NAME:
                    it["value"] = "888"
                    hit = True
        self.assertTrue(hit, "taxonomy 中应存在 LTX破解 面板项")
        old_panels = taxonomy.PANELS
        try:
            taxonomy.PANELS = patched
            self.assertEqual(self.users.get_toolbar_buttons(),
                             [{"label": "LTX破解", "href": "/tags?c5=888"}])
            # 标签不在面板中时回退 /tags?tag=<规范名>（不依赖数值 ID）
            for cat in patched[0]["categories"]:
                cat["items"] = [it for it in cat["items"]
                                if it.get("tag") != constants.LTX_TAG_NAME]
            href = self.users.get_toolbar_buttons()[0]["href"]
            self.assertTrue(href.startswith("/tags?tag="), href)
        finally:
            taxonomy.PANELS = old_panels

    def test_saved_toolbar_not_overridden_by_dynamic_default(self):
        self.users.ensure_schema()
        saved = self.users.save_toolbar_buttons([{"label": "自定义", "href": "/tags?c7=390"}])
        self.assertEqual(self.users.get_toolbar_buttons(), saved)
        patched = copy.deepcopy(dict(taxonomy.PANELS))
        for cat in patched[0]["categories"]:
            for it in cat["items"]:
                if it.get("tag") == constants.LTX_TAG_NAME:
                    it["value"] = "999"
        old_panels = taxonomy.PANELS
        try:
            taxonomy.PANELS = patched
            self.assertEqual(self.users.get_toolbar_buttons(), saved)
        finally:
            taxonomy.PANELS = old_panels


class ListsOverviewBatchTests(TempPathsCase):
    def _seed(self):
        con = sqlite3.connect(str(self.db_path))
        try:
            for i in range(60):
                con.execute("INSERT INTO movies (id, number, title, type, maker_id, director_id, series_id, number_letter) "
                            "VALUES (?, ?, ?, 0, ?, ?, ?, ?)",
                            (f"m{i:03d}", f"SER-{i}", f"片{i}", f"mk{i % 25}", f"dir{i % 25}",
                             f"sr{i % 20}", f"PR{i % 10}"))
            for i in range(70):
                aid = f"a{i:03d}"
                con.execute("INSERT INTO actors (actor_id, name) VALUES (?, ?)", (aid, f"演员{i}"))
                # 前 i%5 部影片关联该演员（制造不同作品数与 0 作品演员）
                for j in range(i % 7):
                    con.execute("INSERT INTO movie_actors (movie_id, actor_id, seq) VALUES (?, ?, 0)",
                                (f"m{j:03d}", aid))
            for kind, prefix, col in (("maker", "mk", "maker_id"), ("director", "dir", "director_id"),
                                      ("series", "sr", "series_id")):
                for i in range(25):
                    con.execute("INSERT INTO entities (kind, entity_id, name) VALUES (?, ?, ?)",
                                (kind, f"{prefix}{i}", f"{kind}-{i}"))
            con.commit()
        finally:
            con.close()
        self.users.ensure_schema()

    def _reference(self):
        fav_actors = []
        for row in self.users.actor_favorites():
            a = self.repo.get_actor(row["actor_id"])
            if not a:
                continue
            a = dict(a)
            a["movie_count"] = self.repo.actor_movie_count(row["actor_id"])
            fav_actors.append(a)
        kind_labels = {v[0]: v[2] for v in filter_url.ENTITY_ROUTES.values() if v[0]}
        fav_entities = []
        for kind in ENTITY_KINDS:
            items = [{"entity_id": r["entity_id"],
                      "name": self.repo.get_entity_name(kind, r["entity_id"]),
                      "movie_count": self.repo.entity_movie_count(kind, r["entity_id"])}
                     for r in self.users.entity_favorites(kind)]
            fav_entities.append({"kind": kind, "label": kind_labels.get(kind, kind), "items": items})
        return fav_actors, fav_entities

    def _main_sql_count(self):
        self.repo.query_cache.clear()
        sqls = []
        with self.repo.session() as con:
            con.set_trace_callback(sqls.append)
            try:
                vm = catalog.lists_overview_view(app=self.app)
            finally:
                con.set_trace_callback(None)
        n_select = sum(1 for s in sqls if s.lstrip().upper().startswith("SELECT"))
        return vm, n_select, sqls

    def test_batch_results_match_per_item_and_constant_sql_count(self):
        self._seed()
        # 批量正确性对比（含 video_code 收藏）
        for i in range(12):
            self.users.set_actor_favorite(f"a{i:03d}", True)
        for kind, prefix, n in (("maker", "mk", 15), ("director", "dir", 12),
                                ("series", "sr", 10)):
            for i in range(n):
                self.users.set_entity_favorite(kind, f"{prefix}{i}", True)
        for code in ("PR0", "PR1", "PR3"):
            self.users.set_entity_favorite("video_code", code, True)
        self.users.set_actor_favorite("a99999", True)  # 主库不存在的合法 ID 演员应跳过

        vm = catalog.lists_overview_view(app=self.app)
        ref_actors, ref_entities = self._reference()
        self.assertEqual(vm.fav_actors, ref_actors)
        self.assertEqual(vm.fav_entities, ref_entities)
        self.assertEqual(len(vm.fav_actors), 12)
        self.assertTrue(all(isinstance(x["movie_count"], int) for x in vm.fav_actors))

        # 去掉 video_code（多条件 LIKE 计数走缓存单项接口）后，主库 SQL 次数不随收藏规模增长
        for code in ("PR0", "PR1", "PR3"):
            self.users.set_entity_favorite("video_code", code, False)
        _vm1, n1, _ = self._main_sql_count()
        # 扩充到 55 个收藏演员、每类 25 个收藏实体
        for i in range(12, 55):
            self.users.set_actor_favorite(f"a{i:03d}", True)
        for kind, prefix in (("maker", "mk"), ("director", "dir"), ("series", "sr")):
            for i in range(15, 25):
                self.users.set_entity_favorite(kind, f"{prefix}{i}", True)
        vm2, n2, _ = self._main_sql_count()
        self.assertEqual(len(vm2.fav_actors), 55)
        self.assertEqual(n1, n2, f"主库 SELECT 次数随收藏数量增长（N+1 回归）: small={n1}, large={n2}")
        self.assertLessEqual(n2, 25, f"批量查询 SQL 条数过多: {n2}")


if __name__ == "__main__":
    unittest.main()
