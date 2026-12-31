#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据安全护栏、纯视图默认参数与连接生命周期回归测试（阶段 6 新增）。"""
from __future__ import annotations

import ast
import contextlib
import http.client
import re
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import importlib as _importlib  # noqa: E402
from avbook.views import links  # noqa: E402
list_page = _importlib.import_module('avbook.views.list_page')
detail_page = _importlib.import_module('avbook.views.detail_page')
from support import HttpFixtureCase  # noqa: E402

_CODE_LINE_RE = re.compile(r"^\s*(?:if\s+\w+.*:|for\s+\w+.*:|return\s+\w|ctx\s*=)")


class PureViewDefaultContextTests(unittest.TestCase):
    def test_no_code_hidden_in_view_docstrings(self):
        for path in sorted((ROOT / "avbook" / "views").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    doc = ast.get_docstring(node) or ""
                    for line in doc.splitlines():
                        self.assertIsNone(
                            _CODE_LINE_RE.search(line),
                            f"{path.name}:{node.lineno} {node.name} docstring 中混入代码: {line!r}")

    def test_tag_href_without_ctx(self):
        href = links.tag_href("颜射", 0)
        self.assertTrue(href.startswith("/tags?tag="), href)

    def test_page_functions_without_ctx_do_not_raise(self):
        from avbook.filtering import FilterSpec
        state = FilterSpec(mtype=0)
        result = {"items": [], "page": 1, "has_next": False, "has_prev": False, "total": 0}
        html = list_page.list_page(state, result)
        self.assertIn("<", html)
        actor_html = list_page._actor_tags_panel(state, "/actors/a1", {"actor_id": "a1"})
        self.assertIn("actor-tags", actor_html)
        d = {
            "movie": {"id": "m1", "number": "N-1", "title": "测试", "type": 0},
            "tags": [], "actors": [], "magnets": [], "preview_images": [],
            "related_actor": [], "related_relative": [], "play_sources": [],
        }
        dhtml = detail_page.detail_page("m1", d)
        self.assertIn("N-1", dhtml)
        from avbook.views import layout
        pages_html = [
            html, actor_html, dhtml, layout._footer(), layout._nav(),
            list_page.not_found_page("m1", "不存在"),
        ]
        for page_html in pages_html:
            self.assertNotIn("default_context", page_html)
            self.assertNotIn("if ctx is None", page_html)


class OverrideSafetyTests(HttpFixtureCase):
    init_user_db = True

    def setUp(self):
        super().setUp()
        con = sqlite3.connect(str(self.db_path))
        try:
            mids = [r[0] for r in con.execute("SELECT id FROM movies WHERE type=0 ORDER BY id LIMIT 2")]
        finally:
            con.close()
        self.mid_a, self.mid_b = mids[0], mids[1]

    def _raw_overrides(self) -> list[tuple]:
        con = sqlite3.connect(str(self.user_path))
        try:
            return con.execute(
                "SELECT movie_id, tag_id, tag_name, action FROM movie_tag_overrides "
                "ORDER BY movie_id, tag_id").fetchall()
        finally:
            con.close()

    def _insert_override(self, mid: str, tid: str, name: str, action: str = "add") -> None:
        con = sqlite3.connect(str(self.user_path))
        try:
            con.execute(
                "INSERT OR REPLACE INTO movie_tag_overrides "
                "(movie_id, tag_id, tag_name, action, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 0, 0)", (mid, tid, name, action))
            con.commit()
        finally:
            con.close()

    def test_broken_vocab_never_deletes_user_overrides(self):
        self._insert_override(self.mid_a, "23", "巨乳")
        before = self._raw_overrides()
        self.assertTrue(before)

        # 破坏临时主库的词表表（模拟 schema 异常），验证规范化安全拒绝
        main = sqlite3.connect(str(self.db_path))
        saved_ddl = [r[0] for r in main.execute(
            "SELECT sql FROM sqlite_master WHERE (tbl_name='tags' OR name='tags') AND sql IS NOT NULL")]
        main.execute("DROP TABLE tags")
        main.commit()
        main.close()
        try:
            changed = self.app.normalize_user_overrides()
            self.assertEqual(changed, 0)
            self.assertEqual(self._raw_overrides(), before, "词表损坏时用户覆盖被改动")
            self.assertFalse((self.user_path.parent / "backups").exists())
        finally:
            main = sqlite3.connect(str(self.db_path))
            for ddl in saved_ddl:
                main.execute(ddl)
            main.commit()
            main.close()

    def test_empty_vocab_never_deletes_user_overrides(self):
        self._insert_override(self.mid_a, "t0:23", "巨乳")
        before = self._raw_overrides()
        main = sqlite3.connect(str(self.db_path))
        main.execute("DELETE FROM movie_tags")
        main.execute("DELETE FROM tags")
        main.commit()
        main.close()
        self.assertEqual(self.app.normalize_user_overrides(), 0)
        self.assertEqual(self._raw_overrides(), before)

    def test_partial_unresolvable_rows_are_preserved_and_backup_created(self):
        # m0000 同时有一条可迁移旧格式和一条当前主库不存在的标签覆盖
        self._insert_override(self.mid_a, "23", "淫亂真實")
        self._insert_override(self.mid_a, "t0:99999999", "主库没有的新ID标签")
        self._insert_override(self.mid_b, "t0:88888888", "另一条孤儿覆盖", action="remove")

        changed = self.app.normalize_user_overrides()
        self.assertEqual(changed, 1)  # 仅 m0000 发生了 tag_id 映射改写；纯孤儿原样保留不改指纹
        rows = self._raw_overrides()
        by_mid = {}
        for mid, tid, name, action in rows:
            by_mid.setdefault(mid, []).append((tid, action))
        self.assertIn(("t0:23", "add"), by_mid[self.mid_a])
        self.assertIn(("t0:99999999", "add"), by_mid[self.mid_a], "孤儿覆盖记录必须原样保留")
        self.assertEqual(by_mid[self.mid_b], [("t0:88888888", "remove")])

        # 已自动创建在线备份
        backups = list((self.user_path.parent / "backups").glob("javdb_user-*.db"))
        self.assertEqual(len(backups), 1)
        # 幂等：再次运行返回 0，不再新增备份
        self.assertEqual(self.app.normalize_user_overrides(), 0)
        self.assertEqual(len(list((self.user_path.parent / "backups").glob("javdb_user-*.db"))), 1)

    def test_tag_id_reuse_conflict_prefers_matching_name(self):
        # 找两个不同 tag_id 的现存标签
        names = self.repo.catalog().tag_id_to_name()
        tid_a = "t0:23"
        other_tid, other_name = next(
            (tid, nm) for tid, nm in sorted(names.items())
            if tid != tid_a and tid.startswith("t0:") and tid.split(":")[1].isdigit())
        # 构造 tag_id 指向 A、但 tag_name 明确属于 B 的错位覆盖
        self._insert_override(self.mid_a, tid_a, other_name)
        changed = self.app.normalize_user_overrides()
        self.assertEqual(changed, 1)
        ov = self.users.get_movie_tag_overrides(self.mid_a)
        self.assertEqual(ov["add"], [other_tid])

    def test_legacy_numeric_still_normalizes(self):
        self._insert_override(self.mid_a, "23", "淫亂真實")
        self.assertEqual(self.app.normalize_user_overrides(), 1)
        self.assertEqual(self.app.normalize_user_overrides(), 0)
        self.assertEqual(self.users.get_movie_tag_overrides(self.mid_a)["add"], ["t0:23"])


class HttpConnectionLifecycleTests(HttpFixtureCase):
    def test_http_requests_close_all_sessions(self):
        orig_session = self.repo.session
        active = [0]

        @contextlib.contextmanager
        def tracked_session():
            with orig_session() as con:
                active[0] += 1
                try:
                    yield con
                finally:
                    active[0] -= 1

        self.repo.session = tracked_session
        try:
            self.assertEqual(active[0], 0)
            for i in range(40):
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
                try:
                    conn.request("GET", "/tags?c10=1", headers={"Connection": "close"})
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 200)
                finally:
                    conn.close()
            import time
            deadline = time.monotonic() + 2.0
            while active[0] != 0 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(active[0], 0, "HTTP 工作线程结束后仍有主库会话未关闭")
        finally:
            self.repo.session = orig_session


if __name__ == "__main__":
    unittest.main()
