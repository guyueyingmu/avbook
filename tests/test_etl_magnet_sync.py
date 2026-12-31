#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""磁力计数重算与增量磁力差异检测测试。

场景：源库 movies.magnets_count 与 magnets 表实际行数不一致（磁力后到计数仍为 0、或标有磁力但无行）。
- 计数以 magnets 表为准重算（全部行 magnet+ed2k）：0 → 有、有 → 0、数量不符都按实际行数改写；
- 增量构建每次都比对源库磁力表与目标 magnets 的按片指纹，爬虫没更新 src.movies 时间戳也能发现；
- 增量也会全表兜底重算计数，旧库中「标有磁力但无行」的影片会归 0 并从「含磁链」筛选中消失。
"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook.etl import util as etl_util  # noqa: E402
from avbook.etl.ddl import SCHEMA_VERSION  # noqa: E402
from avbook.etl.incremental import incremental_build  # noqa: E402
from support import TempDbCase, apply_schema  # noqa: E402


SRC_MOVIE_COLS = (
    "id, number, number_letter, title, origin_title, summary, cover_url, thumb_url, duration, "
    "release_date, score, type, want_watch_count, watched_count, reviews_count, comments_count, "
    "magnets_count, has_cnsub, has_preview_video, has_preview_images, can_play, play_subtitle, "
    "maker_id, maker_name, publisher_id, publisher_name, series_id, series_name, director_id, "
    "director_name, preview_video_url, preview_video_fetched_at, detail_fetched_at, "
    "magnets_fetched_at, list_seen_at")


def _src_movie(mid: str, number: str, magnets_count: int, ts: int) -> tuple:
    return (
        mid, number, number.split("-")[0], f"标题 {number}", None, None, None, None, 90,
        "2026-01-01", 4.0, 0, 0, 0, 0, 0,
        magnets_count, 0, 0, 0, 0, 0,
        None, None, None, None, None, None, None,
        None, None, 0, ts, ts, ts)


def _detail_z() -> bytes:
    detail = {"tags": [], "actors": [], "preview_images": [], "play_sources": [],
              "actor_movies": [], "relative_movies": []}
    return zlib.compress(json.dumps(detail).encode("utf-8"))


def _make_source_db(path: Path, movies: list[tuple], *, web: bool = True) -> None:
    con = sqlite3.connect(str(path))
    try:
        con.execute(
            "CREATE TABLE movies ("
            "id TEXT PRIMARY KEY, number TEXT, number_letter TEXT, title TEXT, origin_title TEXT, "
            "summary TEXT, cover_url TEXT, thumb_url TEXT, duration INTEGER, release_date TEXT, "
            "score REAL, type INTEGER, want_watch_count INTEGER, watched_count INTEGER, "
            "reviews_count INTEGER, comments_count INTEGER, magnets_count INTEGER, has_cnsub INTEGER, "
            "has_preview_video INTEGER, has_preview_images INTEGER, can_play INTEGER, "
            "play_subtitle INTEGER, maker_id TEXT, maker_name TEXT, publisher_id TEXT, "
            "publisher_name TEXT, series_id TEXT, series_name TEXT, director_id TEXT, "
            "director_name TEXT, preview_video_url TEXT, preview_video_fetched_at INTEGER, "
            "detail_fetched_at INTEGER, magnets_fetched_at INTEGER, list_seen_at INTEGER)")
        con.execute("CREATE TABLE movie_raw (movie_id TEXT PRIMARY KEY, detail_z BLOB)")
        con.execute(
            "CREATE TABLE magnets (movie_id TEXT, seq INTEGER, name TEXT, hash TEXT, size INTEGER, "
            "cnsub INTEGER, hd INTEGER, files_count INTEGER, created_at TEXT, raw_z BLOB, "
            "PRIMARY KEY (movie_id, seq))")
        if web:
            con.execute(
                "CREATE TABLE web_ed2k (movie_id TEXT, seq INTEGER, name TEXT, hash TEXT, "
                "size INTEGER, cnsub INTEGER, hd INTEGER, files_count INTEGER, created_at TEXT, "
                "type TEXT, url TEXT, tags TEXT, locked INTEGER, PRIMARY KEY (movie_id, seq))")
        placeholders = ",".join("?" * 35)
        con.executemany(
            f"INSERT INTO movies ({SRC_MOVIE_COLS}) VALUES ({placeholders})", movies)
        con.executemany(
            "INSERT INTO movie_raw (movie_id, detail_z) VALUES (?, ?)",
            [(m[0], _detail_z()) for m in movies])
        con.commit()
    finally:
        con.close()


def _make_target_db(path: Path, movies: list[tuple], *, digest: str) -> None:
    """最小 schema v3 展示库：仅 movies 行（计数同源库）+ meta（版本与 taxonomy 摘要）。"""
    apply_schema(path)
    con = sqlite3.connect(str(path))
    try:
        # 计数沿用源库当前值（模拟之前全量构建的结果）；updated_at = max(3 个抓取时间戳)
        con.executemany(
            "INSERT INTO movies (id, number, title, type, magnets_count, updated_at) "
            "VALUES (?, ?, ?, 0, ?, ?)",
            [(m[0], m[1], m[3], m[16], m[34]) for m in movies])
        con.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", [
            ("schema_version", SCHEMA_VERSION),
            ("taxonomy_digest", digest),
        ])
        con.commit()
    finally:
        con.close()


class MagnetCountBackfillTests(TempDbCase):
    fixture = False

    def test_backfill_recomputes_counts_from_magnets(self):
        con = sqlite3.connect(str(self.db_path))
        try:
            con.executemany(
                "INSERT INTO movies (id, number, title, type, magnets_count) VALUES (?, ?, ?, 0, ?)", [
                    ("m1", "M-1", "零计数但有磁力", 0),
                    ("m2", "M-2", "零计数无磁力", 0),
                    ("m3", "M-3", "源库计数 5 实际 2 行", 5),
                    ("m4", "M-4", "源库计数 3 无磁力行", 3),
                ])
            con.executemany(
                "INSERT INTO magnets (movie_id, seq, type, name, hash, size, created_at, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'app')", [
                    ("m1", 0, "magnet", "a", "h1", 100, "2026-01-01"),
                    ("m1", 1, "ed2k", "b", "h2", 200, "2026-02-01"),
                    ("m3", 0, "magnet", "c", "h3", 300, "2026-03-01"),
                    ("m3", 1, "magnet", "d", "h4", 400, "2026-04-01"),
                ])
            fixed = etl_util._backfill_magnets_counts(con, quiet=True)
            con.commit()
            counts = dict(con.execute("SELECT id, magnets_count FROM movies").fetchall())
        finally:
            con.close()
        self.assertEqual(fixed, 3)  # m1、m3、m4 被改写；m2 本就一致
        self.assertEqual(counts["m1"], 2)  # 0 → 有：按全部行（magnet+ed2k）计数
        self.assertEqual(counts["m2"], 0)  # 仍无磁力
        self.assertEqual(counts["m3"], 2)  # 计数 5 → 实际 2 行
        self.assertEqual(counts["m4"], 0)  # 标有磁力但无行 → 归 0（从「含磁链」消失）

    def test_backfill_changed_only(self):
        con = sqlite3.connect(str(self.db_path))
        try:
            con.executemany(
                "INSERT INTO movies (id, number, title, type, magnets_count) VALUES (?, ?, ?, 0, 0)",
                [("m1", "M-1", "甲"), ("m2", "M-2", "乙")])
            con.executemany(
                "INSERT INTO magnets (movie_id, seq, type, name, hash, source) "
                "VALUES (?, 0, 'magnet', 'a', 'h', 'app')", [("m1",), ("m2",)])
            con.execute("CREATE TEMP TABLE changed (id TEXT PRIMARY KEY) WITHOUT ROWID")
            con.execute("INSERT INTO changed (id) VALUES ('m1')")
            fixed = etl_util._backfill_magnets_counts(con, quiet=True, changed_only=True)
            con.commit()
            counts = dict(con.execute("SELECT id, magnets_count FROM movies").fetchall())
        finally:
            con.close()
        self.assertEqual(fixed, 1)
        self.assertEqual(counts, {"m1": 1, "m2": 0})  # 只修 temp.changed 里的影片


class IncrementalMagnetSyncTests(unittest.TestCase):
    """增量构建：源库只往磁力表加/删行、不改 movies 时间戳与计数，也能同步到展示库。"""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="avbook_mag_sync_")
        self.tmp = Path(self._td.name)
        self.src = self.tmp / "src.db"
        self.dst = self.tmp / "javdb.db"

    def tearDown(self):
        self._td.cleanup()

    def _run(self):
        return incremental_build(self.src, self.dst, user_db="", quiet=True)

    def _add_magnet(self, mid: str, seq: int, *, created: str, hash_: str, name: str,
                    size: int = 500, table: str = "magnets") -> None:
        con = sqlite3.connect(str(self.src))
        try:
            if table == "web_ed2k":
                con.execute(
                    "INSERT INTO web_ed2k (movie_id, seq, name, hash, size, cnsub, hd, files_count, "
                    "created_at, type, url, tags, locked) VALUES (?, ?, ?, ?, ?, 0, 0, 1, ?, 'ed2k', ?, '[]', 0)",
                    (mid, seq, name, hash_, size, created, f"ed2k://|file|{name}|{size}|{hash_}|/"))
            else:
                con.execute(
                    "INSERT INTO magnets (movie_id, seq, name, hash, size, cnsub, hd, files_count, "
                    "created_at, raw_z) VALUES (?, ?, ?, ?, ?, 0, 0, 1, ?, NULL)",
                    (mid, seq, name, hash_, size, created))
            con.commit()
        finally:
            con.close()

    def _dst_state(self):
        con = sqlite3.connect(str(self.dst))
        try:
            movies = {r[0]: (r[1], r[2]) for r in con.execute(
                "SELECT id, magnets_count, magnets_latest_at FROM movies")}
            mags = con.execute(
                "SELECT movie_id, seq, type, name, hash, source FROM magnets ORDER BY movie_id, seq"
            ).fetchall()
        finally:
            con.close()
        return movies, mags

    def test_incremental_detects_magnets_added_later(self):
        from avbook.etl.util import _taxonomy_digest
        movies = [
            _src_movie("m1", "AAA-001", 0, 100),  # 源库计数 0，app 磁力 1 行
            _src_movie("m2", "BBB-002", 0, 200),  # 源库计数 0，仅 web_ed2k 1 行
            _src_movie("m3", "CCC-003", 5, 300),  # 源库计数 5 但无磁力行：保留 5
        ]
        _make_source_db(self.src, movies, web=True)
        _make_target_db(self.dst, movies, digest=_taxonomy_digest())
        self._add_magnet("m1", 0, created="2026-01-01", hash_="h1", name="AAA-001.mp4")
        self._add_magnet("m2", 0, created="2026-02-01", hash_="h2", name="BBB-002.mp4",
                         table="web_ed2k")

        # 第一次增量：movies 时间戳没变（changed_movies=0），但磁力表差异把 m1/m2 纳入变化
        res = self._run()
        tables = res["tables"]
        self.assertEqual(tables["magnet_changed"], 2)
        self.assertEqual(tables["changed"], 2)
        self.assertEqual(tables["magnet_count_fixed"], 3)  # m1/m2 0→1，m3 5→0
        d_movies, d_mags = self._dst_state()
        self.assertEqual(d_movies["m1"], (1, "2026-01-01"))  # 0 → 1
        self.assertEqual(d_movies["m2"], (1, "2026-02-01"))  # 0 → 1
        self.assertEqual(d_movies["m3"], (0, None))  # 标有磁力但无行 → 归 0
        self.assertEqual(d_mags, [
            ("m1", 0, "magnet", "AAA-001.mp4", "h1", "app"),
            ("m2", 0, "ed2k", "BBB-002.mp4", "h2", "web"),
        ])

        # 无任何变化时再跑：磁力指纹一致 → 直接结束
        res2 = self._run()
        self.assertTrue(res2.get("unchanged"))

        # 爬虫后续又给 m1 加一条磁力（movies.magnets_count 仍为 0、时间戳不变）
        self._add_magnet("m1", 1, created="2026-05-01", hash_="h3", name="AAA-001-2.mp4")
        res3 = self._run()
        self.assertEqual(res3["tables"]["magnet_changed"], 1)
        self.assertEqual(res3["tables"]["changed"], 1)
        d_movies, d_mags = self._dst_state()
        self.assertEqual(d_movies["m1"], (2, "2026-05-01"))  # 1 → 2，最新日期更新
        self.assertEqual(len([g for g in d_mags if g[0] == "m1"]), 2)

        # m3：源库计数仍写 5，后来实际加了 1 行磁力 → 按 magnets 实际行数重算为 1
        self._add_magnet("m3", 0, created="2026-06-01", hash_="h9", name="CCC-003.mp4")
        res4 = self._run()
        self.assertEqual(res4["tables"]["magnet_changed"], 1)
        d_movies, _d_mags = self._dst_state()
        self.assertEqual(d_movies["m3"], (1, "2026-06-01"))

        # m1：源库把磁力全部删掉（时间戳仍不变）→ 目标磁力行清空，计数重算为 0
        con = sqlite3.connect(str(self.src))
        try:
            con.execute("DELETE FROM magnets WHERE movie_id = 'm1'")
            con.commit()
        finally:
            con.close()
        res5 = self._run()
        self.assertEqual(res5["tables"]["magnet_changed"], 1)
        d_movies, d_mags = self._dst_state()
        self.assertEqual(d_movies["m1"], (0, None))
        self.assertEqual([g for g in d_mags if g[0] == "m1"], [])

    def test_incremental_without_web_ed2k_table(self):
        from avbook.etl.util import _taxonomy_digest
        movies = [_src_movie("m1", "AAA-001", 0, 100)]
        _make_source_db(self.src, movies, web=False)
        _make_target_db(self.dst, movies, digest=_taxonomy_digest())
        self._add_magnet("m1", 0, created="2026-01-01", hash_="h1", name="AAA-001.mp4")
        res = self._run()
        self.assertEqual(res["tables"]["magnet_changed"], 1)
        d_movies, d_mags = self._dst_state()
        self.assertEqual(d_movies["m1"], (1, "2026-01-01"))
        self.assertEqual(len(d_mags), 1)


if __name__ == "__main__":
    unittest.main()
