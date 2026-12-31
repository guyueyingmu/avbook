#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""有界缓存 BoundedCache 与实例缓存键空间治理测试（容量、TTL、singleflight、版本失效）。"""
from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import HttpFixtureCase, make_spec  # noqa: E402

from avbook.db.cache import BoundedCache  # noqa: E402


class BoundedCacheUnitTests(unittest.TestCase):
    def test_lru_capacity_and_expiry_cleanup(self):
        now = [100.0]
        cache = BoundedCache(maxsize=5, default_ttl=10.0, clock=lambda: now[0])
        for i in range(20):
            cache.put(f"k{i}", i)
        self.assertLessEqual(len(cache), 5)
        self.assertIsNone(cache.get("k0"))
        self.assertEqual(cache.get("k19"), 19)

        # LRU 淘汰最久未访问项：访问 k16 后写入新 key，应优先淘汰 k15
        self.assertEqual(cache.get("k16"), 16)
        cache.put("new", 999)
        self.assertIsNone(cache.get("k15"))
        self.assertEqual(cache.get("k16"), 16)

        # TTL 过期后惰性清理
        now[0] += 11.0
        self.assertIsNone(cache.get("new"))
        self.assertEqual(len(cache), 0)

    def test_singleflight_20_threads_single_loader_execution(self):
        cache = BoundedCache(maxsize=64)
        calls = [0]
        calls_lock = threading.Lock()
        barrier = threading.Barrier(20)
        results = []
        errors = []

        def loader():
            with calls_lock:
                calls[0] += 1
            time.sleep(0.05)
            return {"answer": 42}

        def worker():
            try:
                barrier.wait(timeout=5)
                results.append(cache.get_or_load("hot-key", loader, ttl=30))
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(calls[0], 1)
        self.assertEqual(len(results), 20)
        self.assertTrue(all(r == {"answer": 42} for r in results))

    def test_singleflight_leader_exception_not_cached_and_recoverable(self):
        cache = BoundedCache(maxsize=8)
        attempts = [0]

        def flaky():
            attempts[0] += 1
            if attempts[0] < 2:
                raise RuntimeError("boom")
            return "ok"

        with self.assertRaises(RuntimeError):
            cache.get_or_load("flaky", flaky)
        self.assertEqual(cache.get_or_load("flaky", flaky), "ok")
        self.assertEqual(attempts[0], 2)


class RepoCacheIntegrationTests(HttpFixtureCase):
    init_user_db = True

    def test_count_cache_invalidate_by_override_version(self):
        # 覆盖变化前缓存 count（TTL 内正常命中缓存）
        before = self.repo.count_movies_cached(make_spec(self.repo, {"type": "0", "c1": "23"}))
        self.assertIsInstance(before, int)
        again = self.repo.count_movies_cached(make_spec(self.repo, {"type": "0", "c1": "23"}))
        self.assertEqual(again, before)
        # 选一个原本不含 t0:23 的影片添加覆盖（不调用任何 invalidate_caches）
        base_ids_map = self._ids_for_c1()
        target = self._pick_non_c1(base_ids_map)
        base_rows = self.repo.get_base_tag_rows(target)
        self.users.apply_movie_tag_overrides(
            target, add_ids=["t0:23"], remove_ids=[],
            base_ids=[r["tag_id"] for r in base_rows])
        after = self.repo.count_movies_cached(make_spec(self.repo, {"type": "0", "c1": "23"}))
        self.assertEqual(after, before + 1)

    def test_repo_instances_and_cache_capacity_isolated(self):
        self.repo.query_cache.maxsize = 16
        for i in range(50):
            self.repo.query_cache.put(f"custom-{i}", i)
        self.assertLessEqual(len(self.repo.query_cache), 16)

    def _pick_non_c1(self, c1_ids):
        with self.repo.session() as con:
            rows = con.execute("SELECT id FROM movies WHERE type=0 ORDER BY id").fetchall()
        return next(str(r[0]) for r in rows if str(r[0]) not in c1_ids)

    def _ids_for_c1(self):
        res = self.repo.query_movies(make_spec(self.repo, {"type": "0", "c1": "23"}), page=1, per_page=500)
        return {m["id"] for m in res["items"]}


if __name__ == "__main__":
    unittest.main()
