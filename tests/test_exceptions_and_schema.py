#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用户设置损坏回退、游标/词表非法输入与 DDL 单一事实来源测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook import constants, filtering, taxonomy  # noqa: E402
from avbook.etl import ddl as etl_ddl  # noqa: E402
from support import TempPathsCase  # noqa: E402


class ExceptionNarrowingTests(TempPathsCase):
    def test_user_settings_corrupt_json_falls_back_with_warning(self):
        self.users.ensure_schema()
        con = self.users._conn()
        with self.assertLogs("avbook.userdb.store", level="WARNING"):
            con.execute("INSERT OR REPLACE INTO site_settings (key, value, updated_at) "
                        "VALUES ('navbar_items', '{broken json', 0)")
            self.assertEqual(self.users.get_navbar_items(), list(constants.NAVBAR_DEFAULT_ITEMS))
        with self.assertLogs("avbook.userdb.store", level="WARNING"):
            con.execute("INSERT OR REPLACE INTO site_settings (key, value, updated_at) "
                        "VALUES ('toolbar_buttons', '[{broken', 0)")
            items = self.users.get_toolbar_buttons()
            self.assertEqual(items, list(constants.default_toolbar_items()))
        with self.assertLogs("avbook.userdb.store", level="WARNING"):
            con.execute("INSERT OR REPLACE INTO site_settings (key, value, updated_at) "
                        "VALUES ('favorite_tags', '{bad', 0)")
            self.assertEqual(self.users.get_favorite_tags(), [])

    def test_cursor_and_taxonomy_bad_inputs_safe(self):
        self.assertIsNone(filtering.decode_cursor("!!!not-valid-base64***"))
        self.assertIsNone(filtering.decode_cursor("e30"))  # '{}' 非含字段 dict -> None
        # 非 utf8 字节 base64：decode('utf-8') 抛 UnicodeDecodeError（ValueError 子类）被捕获
        import base64
        bad_utf8 = base64.urlsafe_b64encode(b"\xff\xfe").decode("ascii").rstrip("=")
        self.assertIsNone(filtering.decode_cursor(bad_utf8))
        self.assertEqual(taxonomy.panel("not-an-int"), taxonomy.PANELS[0])
        self.assertEqual(taxonomy.canonical(None, "abc"), "abc")


class SchemaSingleSourceTests(unittest.TestCase):
    def test_ddl_comes_from_packaged_schema_sql(self):
        self.assertTrue(etl_ddl.SCHEMA_SQL_PATH.is_file())
        self.assertEqual(etl_ddl.SCHEMA_SQL_PATH.name, "schema.sql")
        self.assertEqual(etl_ddl.SCHEMA_SQL_PATH.parent.name, "avbook")
        self.assertEqual(len(etl_ddl.CORE_DDL), 9)
        self.assertEqual(len(etl_ddl.TAG_DDL), 6)
        # 所有 DDL 均出自 avbook/schema.sql 中的表定义文本
        raw = etl_ddl.SCHEMA_SQL_PATH.read_text(encoding="utf-8")
        for stmt in etl_ddl.DDL_STATEMENTS:
            tbl = stmt.split()[2] if stmt.split()[1].upper() == "TABLE" else stmt.split()[5]
            self.assertIn(tbl, raw)
        self.assertTrue(etl_ddl.INDEX_SQL)


if __name__ == "__main__":
    unittest.main()
