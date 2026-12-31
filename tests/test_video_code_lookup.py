#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""番号前缀匹配（video_code）SQL 语义等价性与索引走查测试。

回归背景：旧写法对 number_letter / number 套 UPPER() 导致无法使用 NOCASE 索引，
/list 收藏番号计数与 /video_codes/<code> 每次冷查询全表扫描 106 万行（约 0.6~0.8s）。
"""
from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook.db.filters import build_where, video_code_where  # noqa: E402
from avbook.etl import ddl as etl_ddl  # noqa: E402
from avbook.filtering import FilterSpec  # noqa: E402
from support import TempPathsCase  # noqa: E402


def _ref_match(number: str, letter, eid: str) -> bool:
    """原 UPPER 三条件的 Python 参照实现（ASCII 大小写不敏感）。"""
    up = str(eid).upper()
    return ((letter or "").upper() == up
            or str(number).upper() == up
            or str(number).upper().startswith(up + "-"))


class VideoCodeLookupTests(TempPathsCase):
    ROWS = [
        ("m1", "AZSA-001", "AZSA"),
        ("m2", "azsa-002", "AZSA"),      # 小写 number 也要命中
        ("m3", "AZSA", None),            # 仅番号本身
        ("m4", "AZSA_003", "AZSA"),      # 下划线分隔靠 number_letter 命中
        ("m5", "AZSAX-001", "AZSAX"),    # 更长前缀不能串
        ("m6", "XAZSA-001", "XAZSA"),    # 后缀不能串
        ("m7", "AB_CD-1", "AB"),         # eid 含下划线：按字面量匹配，不当 LIKE 通配符
        ("m8", "ABXCD-9", "ABXCD"),
    ]

    def _seed(self):
        with sqlite3.connect(str(self.db_path)) as con:
            con.executemany(
                "INSERT INTO movies (id, number, number_letter, title, type) VALUES (?,?,?,?,0)",
                [(mid, num, letter, num) for mid, num, letter in self.ROWS])
            # 填充行让查询规划器按真实规模倾向走索引而非全表扫描
            con.executemany(
                "INSERT INTO movies (id, number, number_letter, title, type) VALUES (?,?,?,?,0)",
                [(f"f{i:05d}", f"FILL-{i:05d}", "FILL", "filler") for i in range(2000)])
        self.repo.query_cache.clear()

    def test_matches_reference_semantics(self):
        self._seed()
        for eid in ("AZSA", "azsa", "AB_CD", "AB", "AZSAX", "NOPE", "AZSA-001", "AB%"):
            cond, params = video_code_where(eid)
            got = {r[0] for r in self.repo.fetchall(f"SELECT id FROM movies m WHERE {cond}", params)}
            want = {mid for mid, num, letter in self.ROWS if _ref_match(num, letter, eid)}
            self.assertEqual(got, want, f"eid={eid}")

    def test_entity_movie_count_uses_same_rule(self):
        self._seed()
        self.users.ensure_schema()
        self.assertEqual(self.repo.entity_movie_count("video_code", "AZSA"), 4)
        self.assertEqual(self.repo.entity_movie_count("video_code", "AB_CD"), 1)
        self.assertEqual(self.repo.entity_movie_count("video_code", "ABXCD"), 1)

    def test_list_filter_uses_indexed_condition(self):
        self._seed()
        with self.repo.session() as con:
            wc = build_where(con, FilterSpec(video_code="AZSA"),
                             ov=self.repo.overrides(), catalog=self.repo.catalog())
        self.assertIn("number_letter", wc.sql)
        self.assertNotIn("UPPER(", wc.sql)
        self.assertEqual(wc.params, ["AZSA", "AZSA-%", "AZSA"])
        rows = self.repo.fetchall(f"SELECT id FROM movies m {wc.where_sql}", wc.params)
        self.assertEqual({r[0] for r in rows}, {"m1", "m2", "m3", "m4"})

    def test_query_plan_uses_indexes_not_full_scan(self):
        self._seed()
        cond, params = video_code_where("AZSA")
        plan = [tuple(r) for r in self.repo.fetchall(
            f"EXPLAIN QUERY PLAN SELECT count(*) FROM movies m WHERE {cond}", params)]
        text = " | ".join(str(r[-1]) for r in plan)
        self.assertNotIn("SCAN m", text)
        self.assertIn("idx_movies_number_letter_nc", text)
        self.assertIn("idx_movies_number_nc", text)

    def test_schema_and_compat_define_number_letter_index(self):
        raw = etl_ddl.SCHEMA_SQL_PATH.read_text(encoding="utf-8")
        self.assertIn(
            "CREATE INDEX idx_movies_number_letter_nc ON movies(number_letter COLLATE NOCASE)", raw)
        self.assertTrue(any("idx_movies_number_letter_nc" in s for s in etl_ddl.COMPAT_INDEX_SQL))
        with self.repo.session() as con:
            names = {r[1] for r in con.execute("PRAGMA index_list(movies)").fetchall()}
        self.assertIn("idx_movies_number_letter_nc", names)


if __name__ == "__main__":
    unittest.main()
