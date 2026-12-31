#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列表分页 HTTP 行为测试：尾页 lastpage 计数跳转与游标 keyset 翻页。"""
from __future__ import annotations

import sys
from pathlib import Path
import html
import re
import sqlite3
import threading
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook import server  # noqa: E402
from avbook.filtering import FilterSpec, decode_cursor, encode_cursor  # noqa: E402
from avbook.db.listing import cursor_fingerprint  # noqa: E402
from avbook.views import components  # noqa: E402
from support import TempDbCase  # noqa: E402
from support import make_spec  # noqa: E402


class FixturePageHttpTests(TempDbCase):
    fixture = True

    def test_count_movies_and_lastpage_pagination(self):
            """尾页：正常翻页不 count；lastpage=1 时临时 count 并跳到最后一页。"""
            con = sqlite3.connect(str(self.db_path))
            try:
                con.execute(
                    "INSERT INTO movies (id, number, title, type, release_date, duration, score, "
                    "magnets_count, has_cnsub, can_play, has_preview_images, has_preview_video) "
                    "VALUES ('def456', 'DEF-456', '第二部', 0, '2024-01-01', 90, 4.0, 1, 0, 1, 0, 0)")
                con.commit()
            finally:
                con.close()
            self.repo.query_cache.clear()
            # count_movies 与 query_movies 条件一致（含标签 / 排除 / 多标签交集）
            self.assertEqual(self.repo.count_movies(make_spec(self.repo, {"type": "0"})), 2)
            self.assertEqual(self.repo.count_movies(make_spec(self.repo, {"type": "0", "c1": "23"})), 1)
            self.assertEqual(self.repo.count_movies(make_spec(self.repo, {"type": "0", "c1": "145"})), 0)
            self.assertEqual(self.repo.count_movies(make_spec(self.repo, {"type": "0", "ex": "淫乱真实"})), 1)
            self.assertEqual(self.repo.count_movies(FilterSpec(mtype=0, c_params={"c1": ("23",)}, ex_tag_ids=("t0:23",))), 0)
            self.assertEqual(self.repo.count_movies(make_spec(self.repo, {"type": "0", "c1": "23", "c7": "28"})), 1)
            self.assertEqual(self.repo.count_movies(make_spec(self.repo, {"type": "0", "c1": "23", "c4": "17"})), 0)
            res = self.repo.query_movies(make_spec(self.repo, {"type": "0"}), page=1, known_total=2)
            self.assertEqual(res["total"], 2)
            # 分页 HTML：还有下一页时出现「尾页」链接（带 lastpage=1），末页不再出现
            state = make_spec(self.repo, {"c10": "1"}, kind="")
            pag = components._pagination(state, {"page": 1, "has_next": True, "total": None}, ctx=self.view_ctx())
            self.assertIn("尾页", pag)
            self.assertIn("lastpage=1", pag)
            pag_end = components._pagination(state, {"page": 2, "has_next": False, "total": None}, ctx=self.view_ctx())
            self.assertNotIn("lastpage=1", pag_end)

            old_pp = self.repo.per_page
            old_log = server.Handler.log_message
            calls = []
            orig_count = self.repo.count_movies_cached

            def spy_count(spec, ttl=120):
                calls.append(spec)
                return orig_count(spec, ttl=ttl)

            self.repo.per_page = 1
            self.app.repo.count_movies_cached = spy_count
            server.Handler.log_message = lambda self, *a, **k: None
            httpd = server.Server(("127.0.0.1", 0), self.app)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(base + "/tags?c10=1&page=1", timeout=5) as r:
                    page1 = r.read().decode("utf-8")
                self.assertIn("ABC-123", page1)
                self.assertEqual(calls, [])  # 正常页面不 count
                with urllib.request.urlopen(base + "/tags?c10=1&lastpage=1", timeout=5) as r:
                    lastp = r.read().decode("utf-8")
                self.assertEqual(len(calls), 1)  # 只有 lastpage 请求才 count
                self.assertIn("DEF-456", lastp)
                self.assertNotIn("ABC-123", lastp)
                self.assertIn(">2</a>", lastp)
                # 尾页的「上一页」走游标链接，不再带 lastpage=1
                self.assertNotIn("page=1&amp;lastpage=1", lastp)
                m = re.search(r'rel="prev" class="pagination-previous" href="([^"]+)"', lastp)
                prev_href = html.unescape(m.group(1))
                self.assertIn("cursor=", prev_href)
                self.assertNotIn("lastpage=1", prev_href)
                with urllib.request.urlopen(base + prev_href, timeout=5) as r:
                    prevp = r.read().decode("utf-8")
                self.assertIn("ABC-123", prevp)
                self.assertEqual(len(calls), 1)
                # 普通 page 链接不再带 lastpage=1；后端复用已缓存 count 自动走尾页取数
                with urllib.request.urlopen(base + "/tags?c10=1&page=2", timeout=5) as r:
                    page2_plain = r.read().decode("utf-8")
                self.assertIn("DEF-456", page2_plain)
                self.assertEqual(len(calls), 1)
                # query_movies 尾页反向取数：第一页仍走正向，末页反向
                r1 = self.repo.query_movies(make_spec(self.repo, {"type": "0"}), page=1, per_page=1, known_total=2, tail=True)
                r2 = self.repo.query_movies(make_spec(self.repo, {"type": "0"}), page=2, per_page=1, known_total=2, tail=True)
                self.assertEqual([m["id"] for m in r1["items"]], ["abc123"])
                self.assertTrue(r1["has_next"])
                self.assertEqual([m["id"] for m in r2["items"]], ["def456"])
                self.assertFalse(r2["has_next"])
                self.assertTrue(r2["has_prev"])
            finally:
                httpd.shutdown()
                httpd.server_close()
                server.Handler.log_message = old_log
                self.app.repo.count_movies_cached = orig_count
                self.repo.per_page = old_pp

    def test_cursor_keyset_pagination(self):
            """上一页/下一页走 keyset 游标：不 count、不 OFFSET；筛选变化旧游标失效。"""
            con = sqlite3.connect(str(self.db_path))
            try:
                con.executemany(
                    "INSERT INTO movies (id, number, title, type, release_date, duration, score, "
                    "magnets_count, has_cnsub, can_play, has_preview_images, has_preview_video) "
                    "VALUES (?, ?, ?, 0, ?, 90, ?, 1, 0, 1, 0, 0)",
                    [("def456", "DEF-456", "第二部", "2024-01-01", 4.0),
                     ("null789", "NULL-789", "无日期", None, None)])
                con.commit()
            finally:
                con.close()
            self.repo.query_cache.clear()
            args = make_spec(self.repo, {"type": "0"})
            fp = cursor_fingerprint(args)
            self.assertNotEqual(fp, cursor_fingerprint(make_spec(self.repo, {"type": "0", "c1": "23"})))
            tok = encode_cursor("date", "2025-01-01", "abc123", "next", 2, fp)
            self.assertNotIn("=", tok)
            dec = decode_cursor(tok)
            self.assertEqual((dec["s"], dec["v"], dec["i"], dec["d"], dec["p"], dec["f"]),
                             ("date", "2025-01-01", "abc123", "next", 2, fp))
            self.assertIsNone(decode_cursor("bad!"))
            self.assertIsNone(decode_cursor(""))
            # 日期倒序 NULL 最后：abc123(2025) → def456(2024) → null789(NULL)
            r = self.repo.query_movies(make_spec(self.repo, args), page=2, per_page=1,
                                cursor={"s": "date", "v": "2025-01-01", "i": "abc123",
                                        "d": "next", "p": 2, "f": fp})
            self.assertEqual([m["id"] for m in r["items"]], ["def456"])
            self.assertTrue(r["has_next"])
            self.assertTrue(r["has_prev"])
            r = self.repo.query_movies(make_spec(self.repo, args), page=3, per_page=1,
                                cursor={"s": "date", "v": "2024-01-01", "i": "def456",
                                        "d": "next", "p": 3, "f": fp})
            self.assertEqual([m["id"] for m in r["items"]], ["null789"])
            self.assertFalse(r["has_next"])
            # 从 NULL 游标往回翻 → 上一页 def456
            r = self.repo.query_movies(make_spec(self.repo, args), page=2, per_page=1,
                                cursor={"s": "date", "v": None, "i": "null789",
                                        "d": "prev", "p": 2, "f": fp})
            self.assertEqual([m["id"] for m in r["items"]], ["def456"])
            self.assertTrue(r["has_prev"])
            self.assertTrue(r["has_next"])
            # 数值排序（score）keyset 同样工作
            r = self.repo.query_movies(make_spec(self.repo, {"type": "0", "sort": "score"}), page=2, per_page=1,
                                cursor={"s": "score", "v": 4.5, "i": "abc123",
                                        "d": "next", "p": 2, "f": fp})
            self.assertEqual([m["id"] for m in r["items"]], ["def456"])

            old_pp = self.repo.per_page
            old_log = server.Handler.log_message
            calls = []
            orig_count = self.repo.count_movies_cached

            def spy_count(a, ttl=120):
                calls.append(a)
                return orig_count(a, ttl=ttl)

            self.repo.per_page = 1
            self.app.repo.count_movies_cached = spy_count
            server.Handler.log_message = lambda self, *a, **k: None
            httpd = server.Server(("127.0.0.1", 0), self.app)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"

                def get(path):
                    with urllib.request.urlopen(base + path, timeout=5) as r:
                        return r.read().decode("utf-8")

                def link_of(page_html, rel):
                    m = re.search(r'rel="%s" class="pagination-[a-z]+" href="([^"]+)"' % rel,
                                  page_html)
                    return html.unescape(m.group(1)) if m else None

                page1 = get("/tags?c10=1&page=1")
                self.assertIn("ABC-123", page1)
                next_href = link_of(page1, "next")
                self.assertIsNotNone(next_href)
                self.assertIn("cursor=", next_href)
                self.assertNotIn("lastpage=1", next_href)
                self.assertEqual(calls, [])  # 正常页面不 count
                page2 = get(next_href)
                self.assertIn("DEF-456", page2)
                self.assertNotIn("ABC-123", page2)
                prev_href = link_of(page2, "prev")
                self.assertIn("cursor=", prev_href)
                self.assertEqual(calls, [])  # 游标翻页也不 count
                page1b = get(prev_href)
                self.assertIn("ABC-123", page1b)
                self.assertNotIn("DEF-456", page1b)
                self.assertEqual(calls, [])
                # 筛选条件变化 → 旧游标指纹不匹配，自动忽略（回落到普通 page 查询）
                tok_next = next_href.split("cursor=")[1].split("&")[0]
                changed = get(f"/tags?c10=1&c1=23&page=1&cursor={tok_next}")
                self.assertIn("ABC-123", changed)
                self.assertNotIn("DEF-456", changed)
                # 手动改 URL 的 page 与游标内页码不一致 → 以 page 为准（忽略游标）
                mismatched = get(f"/tags?c10=1&page=1&cursor={tok_next}")
                self.assertIn("ABC-123", mismatched)
                self.assertNotIn("DEF-456", mismatched)
            finally:
                httpd.shutdown()
                httpd.server_close()
                server.Handler.log_message = old_log
                self.app.repo.count_movies_cached = orig_count
                self.repo.per_page = old_pp

