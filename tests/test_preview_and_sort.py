#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""磁力更新时间排序（回填 + 游标分页）与预览图压缩测试。"""
from __future__ import annotations

import unittest
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook import filtering  # noqa: E402
from avbook.db.listing import cursor_fingerprint  # noqa: E402
from avbook.etl import util as etl_util  # noqa: E402
from avbook.preview import compact_preview_rows, compact_preview_table  # noqa: E402
from avbook.views import components  # noqa: E402
from avbook.views import constants as vconst  # noqa: E402
from avbook.views import links  # noqa: E402
from support import TempDbCase, make_spec  # noqa: E402


class PreviewAndSortTests(TempDbCase):
    fixture = True

    def test_magnets_latest_sort_and_backfill(self):
            """磁力更新时间排序：movies.magnets_latest_at 回填（magnet+ed2k 全部行取 MAX）与游标分页。"""
            con = sqlite3.connect(str(self.db_path))
            try:
                con.executemany(
                    "INSERT INTO movies (id, number, title, type, release_date, duration, score, "
                    "magnets_count, has_cnsub, can_play, has_preview_images, has_preview_video) "
                    "VALUES (?, ?, ?, 0, ?, 90, 4.0, ?, 0, 1, 0, 0)", [
                        ("def456", "DEF-456", "第二部", "2024-01-01", 2),
                        ("ghi789", "GHI-789", "第三部", "2023-01-01", 0),
                    ])
                con.executemany(
                    "INSERT INTO magnets (movie_id, seq, type, name, hash, created_at, source) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'app')", [
                        ("abc123", 0, "magnet", "a", "h1", "2026-01-01"),
                        ("abc123", 1, "ed2k", "b", "h2", "2026-03-05"),
                        ("abc123", 2, "magnet", "c", "h3", ""),
                        ("def456", 0, "magnet", "d", "h4", "2026-02-01"),
                        ("def456", 1, "magnet", "e", "h5", None),
                    ])
                self.assertFalse(etl_util._ensure_magnets_latest_column(con))  # 新 schema 已有该列
                etl_util._backfill_magnets_latest(con, quiet=True)
                con.commit()
            finally:
                con.close()
            self.repo.query_cache.clear()
            dargs = make_spec(self.repo, {"type": "0", "sort": "magnets"})
            res = self.repo.query_movies(dargs, page=1)
            self.assertEqual([m["id"] for m in res["items"]], ["abc123", "def456", "ghi789"])
            self.assertEqual(res["items"][0]["magnets_latest_at"], "2026-03-05")  # ed2k 也参与 MAX
            self.assertIsNone(res["items"][2]["magnets_latest_at"])
            # keyset 游标（排序值 + id）翻页：per_page=1 逐页取
            fp = cursor_fingerprint(dargs)
            page1 = self.repo.query_movies(dargs, page=1, per_page=1)
            cur = filtering.encode_cursor("magnets", page1["items"][0]["magnets_latest_at"],
                                   page1["items"][0]["id"], "next", 2, fp)
            page2 = self.repo.query_movies(dargs, page=2, per_page=1, cursor=filtering.decode_cursor(cur))
            self.assertEqual([m["id"] for m in page2["items"]], ["def456"])
            # 排序按钮文案与 URL（搜索页 sort=magnets 保留参数）
            st = make_spec(self.repo, {"type": "0"})
            bar = components._view_toolbar(st, sort_buttons=vconst.ENTITY_SORT_BUTTONS, ctx=self.view_ctx())
            self.assertIn("磁力更新（新→旧）", bar)
            self.assertIn("sort=magnets", bar)
            st_search = make_spec(self.repo, {"q": "abc", "sort": "magnets"}, base="/search")
            self.assertEqual(st_search.sort, "magnets")
            self.assertIn("sort=magnets",
                          links.list_url(st_search, page=1, base="/search", ctx=self.view_ctx()))

    def test_preview_images_compaction(self):

            # 可推导：同前缀/扩展名、seq 从 0 连续、末尾数字随 seq +1 → 只留最大行
            self.assertEqual(
                compact_preview_rows([
                    (0, "https://x/samples/ab/abc_l_1.jpg"),
                    (1, "https://x/samples/ab/abc_l_2.jpg"),
                    (2, "https://x/samples/ab/abc_l_3.jpg"),
                ]),
                [(2, "https://x/samples/ab/abc_l_3.jpg")])
            # 数字跳号 / seq 空号 / 前缀混用 / 特殊格式 → 原样保留
            for rows in (
                [(0, "https://x/a_l_0.jpg"), (1, "https://x/a_l_2.jpg")],
                [(0, "https://x/a_l_0.jpg"), (2, "https://x/a_l_2.jpg")],
                [(0, "https://x/a_l_0.jpg"), (1, "https://y/a_l_1.jpg")],
                [(0, "https://x/a_l_0.jpg"), (1, "https://x/b.jpg")],
                [(0, "https://x/a_l_0.jpg")],
            ):
                self.assertEqual(compact_preview_rows(rows), rows)

            con = sqlite3.connect(str(self.db_path))
            try:
                con.execute("DELETE FROM preview_images WHERE movie_id IN ('abc123', 'def456', 'ghi789')")
                con.executemany(
                    "INSERT INTO preview_images (movie_id, seq, url) VALUES (?, ?, ?)", [
                        ("abc123", 0, "https://x/s/abc_l_1.jpg"),
                        ("abc123", 1, "https://x/s/abc_l_2.jpg"),
                        ("abc123", 2, "https://x/s/abc_l_3.jpg"),
                        ("abc123", 3, "https://x/s/abc_l_4.jpg"),
                        ("def456", 0, "https://x/s/def_l_0.jpg"),
                        ("def456", 1, "https://x/s/def_l_3.jpg"),
                        ("ghi789", 0, "https://x/s/ghi_l_0.jpg"),
                    ])
                con.commit()
                kept = compact_preview_table(con, quiet=True)
                con.commit()
            finally:
                con.close()
            self.assertEqual(kept, 4)  # abc123 留 1 + def456 留 2 + ghi789 留 1
            self.repo.query_cache.clear()
            self.assertEqual(self.repo.get_preview_images("abc123"), [
                "https://x/s/abc_l_1.jpg", "https://x/s/abc_l_2.jpg",
                "https://x/s/abc_l_3.jpg", "https://x/s/abc_l_4.jpg"])
            self.assertEqual(self.repo.get_preview_images("def456"), [
                "https://x/s/def_l_0.jpg", "https://x/s/def_l_3.jpg"])
            self.assertEqual(self.repo.get_preview_images("ghi789"), ["https://x/s/ghi_l_0.jpg"])
            self.assertEqual(self.repo.get_preview_images("none"), [])


if __name__ == "__main__":
    unittest.main()
