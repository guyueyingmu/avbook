#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""空库查询、TagCatalog 只读缓存与 ETL 词表收尾/用户覆盖可解析性校验测试。"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook.etl import util as etl_util  # noqa: E402
from avbook.etl.finalize import finalize_tag_tables, write_meta  # noqa: E402
from support import TempDbCase, apply_schema, make_spec  # noqa: E402


class EmptyDbQueryTests(TempDbCase):
    fixture = False

    def test_db_queries_on_empty_schema(self):
            con = sqlite3.connect(str(self.db_path))
            try:
                ver = con.execute(
                    "SELECT value FROM meta WHERE key='schema_version'").fetchone()[0]
            finally:
                con.close()
            self.assertEqual(ver, "3")
            self.assertEqual(self.repo.type_counts(), {0: 0, 1: 0, 2: 0, 3: 0, 4: 0})
            res = self.repo.query_movies(make_spec(self.repo, {}))
            self.assertEqual(res["items"], [])
            self.assertIsNone(self.repo.get_movie("abc123"))
            self.assertEqual(self.repo.get_tags("abc123"), [])

    def test_tag_cache_hits_between_calls(self):
            # 回归：同一主库 stamp 多次获取应命中同一不可变 TagCatalog 实例，且对外只读
            c1 = self.repo.catalog()
            c2 = self.repo.catalog()
            self.assertIs(c1, c2)
            self.assertIs(c1.tag_id_to_name(), c2.tag_id_to_name())
            with self.assertRaises(TypeError):
                c1.tag_id_to_name()["t0:hack"] = "x"


class EtlFinalizeAndOverrideTests(unittest.TestCase):
    """ETL 用户覆盖可解析性批量校验与词表收尾编排测试（仅用临时库）。"""

    def test_validate_overrides_batch_types_and_meta_key(self):
        tmp = Path(tempfile.mkdtemp(prefix="avbook_etl_test_"))
        try:
            main_path = tmp / "main.db"
            user_path = tmp / "user.db"
            apply_schema(main_path)
            con = sqlite3.connect(str(main_path))
            try:
                # 1 部既有影片 + 520 部批量影片（验证 500 分块边界）
                con.execute("INSERT INTO movies (id, number, title, type) VALUES ('m1', 'N-1', '甲', 0)")
                con.executemany(
                    "INSERT INTO movies (id, number, title, type) VALUES (?, ?, ?, 0)",
                    [(f"b{i:03d}", f"B-{i}", f"批{i}", ) for i in range(520)])
                con.execute("INSERT INTO movie_tags (movie_id, tag_id) VALUES ('m1', 't0:23')")
                con.commit()
            finally:
                con.close()

            ucon = sqlite3.connect(str(user_path))
            try:
                ucon.execute(
                    "CREATE TABLE movie_tag_overrides ("
                    "movie_id TEXT NOT NULL, tag_id TEXT NOT NULL, tag_name TEXT NOT NULL DEFAULT '', "
                    "action TEXT NOT NULL, PRIMARY KEY (movie_id, tag_id))")
                rows = [
                    ("m1", "t0:23", "淫乱真实", "add"),
                    ("m1", "t1:8", "", "add"),  # m1 是 type 0，t1:8 跨 type 且不在 tag_names 由 name_index 决定
                    ("m_missing", "t0:23", "淫乱真实", "add"),  # 主库不存在的影片必须跳过
                    ("m1", "t0:99999999", "词表外孤儿", "add"),  # 解析不到目标 tag_id 必须跳过
                ]
                for i in range(520):
                    rows.append((f"b{i:03d}", "t0:23", "淫乱真实", "add"))
                ucon.executemany(
                    "INSERT INTO movie_tag_overrides (movie_id, tag_id, tag_name, action) VALUES (?, ?, ?, ?)", rows)
                ucon.commit()
            finally:
                ucon.close()

            tag_counts = {"t0:23": 521, "t1:8": 0}
            tag_names = {"t0:23": "淫乱真实"}
            stats = etl_util._new_stats()
            con = sqlite3.connect(str(main_path))
            try:
                finalize_tag_tables(
                    con, user_path, stats, tag_counts, quiet=True,
                    tag_names=tag_names, reset_existing=True)
                # 主库 movie_tags 基座未被用户覆盖改写
                mt = con.execute("SELECT movie_id, tag_id FROM movie_tags").fetchall()
                self.assertEqual(mt, [("m1", "t0:23")])
                stats["movies"] = 521
                con.execute("DELETE FROM meta")
                write_meta(con, Path("/src/crawler.db"), stats)
                meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            finally:
                con.close()

            # 可解析：m1/t0:23 + 520 批量影片 = 521；跨 type t1:8 与孤儿标签、不存在影片共 3 条跳过
            # 注：tag_counts['t1:8']=0 不在 live 词表内，但 tags 表插入仅写 cnt>0；若 t1:8 未在 tag_names 则按名称兜底解析失败
            self.assertEqual(stats["tag_overrides_resolvable"], 521)
            self.assertEqual(stats["tag_overrides_skipped"], 3)
            self.assertEqual(stats["tags"], 1)
            self.assertGreater(stats["panel_items"], 0)
            self.assertGreater(stats["concepts"], 0)
            self.assertEqual(meta.get("tag_overrides_resolvable"), "521")
            self.assertNotIn("tag_overrides_applied", meta)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
