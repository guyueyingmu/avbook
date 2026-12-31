#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实例隔离、会话连接生命周期、只读保护与版本化用户库迁移测试。"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import apply_schema  # noqa: E402

from avbook import config  # noqa: E402
from avbook.db import CatalogRepo  # noqa: E402
from avbook.userdb import UserStore, USER_DB_VERSION  # noqa: E402


class ConnectionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="avbook_conn_"))
        self.db_a = self.tmp / "a.db"
        self.db_b = self.tmp / "b.db"
        for p, name in ((self.db_a, "片A"), (self.db_b, "片B")):
            apply_schema(p)
            con = sqlite3.connect(str(p))
            con.execute("INSERT INTO movies (id, number, title, type) VALUES ('id1', 'N1', ?, 0)", (name,))
            con.commit()
            con.close()
        self.ua = self.tmp / "ua.db"
        self.ub = self.tmp / "ub.db"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_repo_instances_isolated_across_threads(self):
        ra = CatalogRepo(self.db_a)
        rb = CatalogRepo(self.db_b)
        self.assertEqual(ra.get_movie("id1")["title"], "片A")
        self.assertEqual(rb.get_movie("id1")["title"], "片B")
        # 嵌套会话复用同一连接，退出最外层立即释放
        with ra.session() as c1:
            with ra.session() as c2:
                self.assertIs(c1, c2)
        with self.assertRaises(RuntimeError):
            ra._active_connection()
        self.assertEqual(ra.get_movie("id1")["title"], "片A")

        results: list = []
        barrier = threading.Barrier(2)

        def worker(repo, label):
            with repo.session():
                barrier.wait(timeout=5)
                for _ in range(20):
                    results.append(repo.get_movie("id1")["title"])
                with self.assertRaises(sqlite3.OperationalError):
                    repo._active_connection().execute("DELETE FROM movies")

        ta = threading.Thread(target=worker, args=(ra, "A"))
        tb = threading.Thread(target=worker, args=(rb, "B"))
        ta.start()
        tb.start()
        ta.join(timeout=10)
        tb.join(timeout=10)
        self.assertEqual(results.count("片A"), 20)
        self.assertEqual(results.count("片B"), 20)
        self.assertEqual(len(results), 40)

    def test_main_db_readonly_uri_and_query_only(self):
        ra = CatalogRepo(self.db_a)
        self.assertIsNotNone(ra.get_movie("id1"))
        with ra.session() as con:
            dbs = [r[1] for r in con.execute("PRAGMA database_list").fetchall()]
            self.assertEqual(dbs, ["main"])
            self.assertEqual(con.execute("PRAGMA query_only").fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("INSERT INTO movies (id, title) VALUES ('x', 'x')")
        self.assertEqual(ra.get_movie("id1")["title"], "片A")

    def test_user_store_instances_isolated_and_versioned_migration(self):
        sa = UserStore(self.ua)
        sb = UserStore(self.ub)
        try:
            sa.set_mark("id1", "want", True)
            self.assertEqual(sb.get_mark("id1"), {"id": "id1", "want": False, "watched": False})
            sb.ensure_schema()
            with sb._lock:
                ver = sb._conn().execute("PRAGMA user_version").fetchone()[0]
                cols = {r[1] for r in sb._conn().execute("PRAGMA table_info(movie_tag_overrides)")}
            self.assertEqual(ver, USER_DB_VERSION)
            self.assertIn("tag_name", cols)
            self.assertEqual(sa.get_mark("id1"), {"id": "id1", "want": True, "watched": False})
            # 外部连接写入同一用户库时 PRAGMA data_version 变化可被感知
            sb.user_data_version()
            before_ver = sb.user_data_version()
            ext = sqlite3.connect(str(self.ub))
            ext.execute("INSERT OR REPLACE INTO movie_marks (movie_id, want, watched, updated_at) VALUES ('id2', 1, 0, 1)")
            ext.commit()
            ext.close()
            self.assertNotEqual(sb.user_data_version(), before_ver)
        finally:
            sa.close()
            sb.close()

    def test_target_base_dynamic_and_settings(self):
        old_env = os.environ.get("JAVDB_SITE_TARGET_BASE")
        try:
            os.environ["JAVDB_SITE_TARGET_BASE"] = "https://example1.invalid/"
            self.assertEqual(config.get_target_base(), "https://example1.invalid")
            os.environ["JAVDB_SITE_TARGET_BASE"] = "https://example2.invalid/"
            self.assertEqual(config.get_target_base(), "https://example2.invalid")
        finally:
            if old_env is None:
                os.environ.pop("JAVDB_SITE_TARGET_BASE", None)
            else:
                os.environ["JAVDB_SITE_TARGET_BASE"] = old_env
        s = config.Settings.from_dirs(data_dir=self.tmp, db_path=self.db_b)
        self.assertEqual(s.db_path, self.db_b.resolve())
        self.assertEqual(s.user_db_path, (self.tmp.resolve() / "javdb_user.db"))


if __name__ == "__main__":
    unittest.main()
