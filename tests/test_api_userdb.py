#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用户库标记/清单/收藏标签/导航栏与工具栏设置接口数据层测试。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sqlite3  # noqa: E402
from avbook.views import components  # noqa: E402
from avbook.services.tags import resolve_favorite_tags  # noqa: E402
from support import TempDbCase  # noqa: E402
from support import make_spec  # noqa: E402

import importlib as _importlib  # noqa: E402
vsetting = _importlib.import_module("avbook.views.settings_page")

class FavoriteTagsTests(TempDbCase):
    fixture = True

    def test_favorite_tags(self):
            """我喜欢的标签：用户库保存/校验、筛选面板红色 class、设置页候选与弹窗。"""
            self.users.ensure_schema()
            self.assertEqual(self.users.get_favorite_tags(), [])
            saved = self.users.save_favorite_tags([
                {"tag_id": " t0:23 ", "tag_name": " 淫乱真实 "},
                {"tag_id": "t0:23", "tag_name": "dup"},
                {"tag_id": "t1:8", "tag_name": "顏射"},
            ])
            self.assertEqual(saved, [
                {"tag_id": "t0:23", "tag_name": "淫乱真实"},
                {"tag_id": "t1:8", "tag_name": "顏射"},
            ])
            self.assertEqual(self.users.get_favorite_tags(), saved)
            for bad in (None, "x", [{"tag_id": "", "tag_name": "x"}], [{"tag_name": "x"}],
                        ["t0:23"], [{"tag_id": "t0:23", "tag_name": "x"}] * 301):
                with self.assertRaises(ValueError, msg=str(bad)):
                    self.users.save_favorite_tags(bad)
            self.assertEqual(self.users.get_favorite_tags(), saved)  # 非法保存不影响已保存值

            # 列表页筛选面板：喜欢的标签带 is-favorite；未选中的普通标签没有
            st = make_spec(self.repo, {"type": "0"})
            html = components._tags_panel(st, ctx=self.view_ctx())
            self.assertIn('class="tag is-favorite" href="/tags?c1=23"', html)
            self.assertIn('class="tag" href="/tags?c1=145"', html)
            # 已选中状态：is-info + is-favorite
            st_act = make_spec(self.repo, {"type": "0", "c1": "23"})
            html_act = components._tags_panel(st_act, ctx=self.view_ctx())
            self.assertIn('class="tag is-info is-favorite"', html_act)

            # 主库重建后 tag_id 变化：按 (type, 标签名) 兜底解析
            self.users.save_favorite_tags([{"tag_id": "t0:old999", "tag_name": "淫乱真实"}])
            resolved = {it["tag_id"] for it in resolve_favorite_tags(self.app)}
            self.assertEqual(resolved, {"t0:23"})
            self.assertEqual(self.view_ctx().fav_tag_ids, frozenset({"t0:23"}))

            # 设置页候选：按类别面板分组、已选标记 checked、非面板已选标签兜底分组
            self.users.save_favorite_tags([
                {"tag_id": "t0:23", "tag_name": "淫乱真实"},
                {"tag_id": "t0:999", "tag_name": "自建标签"},
            ])
            con = sqlite3.connect(str(self.db_path))
            try:
                con.execute(
                    "INSERT INTO tags (tag_id, type, name, movie_count) VALUES ('t0:999', 0, '自建标签', 0)")
                con.commit()
            finally:
                con.close()
            self.repo.query_cache.clear()
            cats = self.repo.favorite_tag_categories(["t0:23", "t0:999"])
            flat = {t["tag_id"]: t for c in cats for t in c["tags"]}
            self.assertTrue(flat["t0:23"]["checked"])
            self.assertFalse(flat["t0:145"]["checked"])
            self.assertTrue(flat["t0:999"]["checked"])
            self.assertTrue(any(c["label"].startswith("有码 · ") for c in cats))
            self.assertEqual(cats[-1]["label"], "其他已选标签")
            self.assertEqual([t["tag_id"] for t in cats[-1]["tags"]], ["t0:999"])
            page = vsetting.setting_page(
                [{"label": "清单", "href": "/lists"}], [],
                self.users.get_favorite_tags(), cats, ctx=self.view_ctx())
            self.assertIn("data-fav-tags-editor", page)
            self.assertIn('id="fav-tag-modal"', page)
            self.assertIn('data-fav-tag-id="t0:23"', page)
            self.assertIn('data-tag-id="t0:23" checked', page)
            self.assertIn("编辑我喜欢的标签", page)

class UserDbSettingsTests(TempDbCase):
    fixture = False

    def test_userdb_marks_and_lists(self):
            self.users.ensure_schema()
            self.assertEqual(self.users.get_mark("abc123"), {"id": "abc123", "want": False, "watched": False})
            self.assertTrue(self.users.set_mark("abc123", "want", True)["want"])
            self.assertTrue(self.users.get_mark("abc123")["want"])
            lst = self.users.create_list("测试清单")
            self.assertEqual(lst["count"], 0)
            res = self.users.toggle_list_item("abc123", lst["id"], add=True)
            self.assertEqual(res, {"in_list": True, "count": 1})
            self.assertEqual(self.users.movie_lists("abc123"), [{"id": lst["id"], "name": "测试清单"}])

    def test_navbar_settings(self):
            self.users.ensure_schema()
            self.assertEqual(self.users.get_navbar_items(), [{"label": "清单", "href": "/lists"}])
            saved = self.users.save_navbar_items([
                {"label": " 清单 ", "href": " /lists "},
                {"label": "首页", "href": "/tags"},
                {"label": "外链", "href": "https://example.com/a"},
            ])
            self.assertEqual(saved[0], {"label": "清单", "href": "/lists"})
            self.assertEqual(len(saved), 3)
            self.assertEqual(self.users.get_navbar_items(), saved)
            # 清空后返回空列表（不再回退默认）
            self.assertEqual(self.users.save_navbar_items([]), [])
            self.assertEqual(self.users.get_navbar_items(), [])
            for bad in (None, "x", [{"label": "", "href": "/lists"}],
                        [{"label": "x", "href": "javascript:alert(1)"}],
                        [{"label": "x", "href": "//evil.com"}],
                        [{"label": "x", "href": "/a b"}],
                        [{"label": "x" * 21, "href": "/x"}],
                        [{"label": "x", "href": "/x"}] * 13):
                with self.assertRaises(ValueError, msg=str(bad)):
                    self.users.save_navbar_items(bad)
            self.assertEqual(self.users.get_navbar_items(), [])  # 非法保存不影响已保存值

            # 列表工具栏快捷按钮：默认 LTX破解 → 保存/校验/渲染/清空
            self.assertEqual(self.users.get_toolbar_buttons(),
                             [{"label": "LTX破解", "href": "/tags?c7=390"}])
            saved_tb = self.users.save_toolbar_buttons([
                {"label": " LTX ", "href": " /tags?c7=390 "},
                {"label": "首页", "href": "/tags"},
            ])
            self.assertEqual(saved_tb, [{"label": "LTX", "href": "/tags?c7=390"},
                                        {"label": "首页", "href": "/tags"}])
            self.assertEqual(self.users.get_toolbar_buttons(), saved_tb)
            st = make_spec(self.repo, {"type": "0"})
            bar = components._view_toolbar(st, ctx=self.view_ctx())
            self.assertIn('href="/tags?c7=390">LTX</a>', bar)
            self.assertIn('href="/tags">首页</a>', bar)
            for bad in (None, "x", [{"label": "", "href": "/tags"}],
                        [{"label": "x", "href": "javascript:alert(1)"}],
                        [{"label": "x", "href": "//evil.com"}],
                        [{"label": "x" * 21, "href": "/x"}],
                        [{"label": "x", "href": "/x"}] * 13):
                with self.assertRaises(ValueError, msg=str(bad)):
                    self.users.save_toolbar_buttons(bad)
            self.assertEqual(self.users.get_toolbar_buttons(), saved_tb)  # 非法保存不影响已保存值
            self.assertEqual(self.users.save_toolbar_buttons([]), [])
            self.assertEqual(self.users.get_toolbar_buttons(), [])
            self.assertNotIn("toolbar-shortcut", components._view_toolbar(st, ctx=self.view_ctx()))

    def test_theme_override_settings(self):
            self.users.ensure_schema()
            self.assertIsNone(self.users.get_theme_override())
            saved = self.users.save_theme_override("pornhub", {
                "primary": "#ff6600", "bg": "#000000", "card": "bad;", "nav": "#ff0000",
            })
            self.assertEqual(saved, {"preset": "pornhub",
                                     "overrides": {"primary": "#ff6600", "bg": "#000000"}})
            self.assertEqual(self.users.get_theme_override(), saved)
            # 预设名大小写/空白归一；非法预设报错且不影响已保存值
            self.assertEqual(self.users.save_theme_override(" Default ", {})["preset"], "default")
            for bad in ("nope", "", None):
                with self.assertRaises(ValueError, msg=str(bad)):
                    self.users.save_theme_override(bad)
            self.assertEqual(self.users.get_theme_override()["preset"], "default")
            # 损坏数据回退 None（跟随 config.toml）
            con = sqlite3.connect(str(self.user_path))
            try:
                con.execute("UPDATE site_settings SET value='{bad json' WHERE key='theme'")
                con.commit()
            finally:
                con.close()
            self.assertIsNone(self.users.get_theme_override())
            self.users.save_theme_override("pornhub", {})
            self.users.clear_theme_override()
            self.assertIsNone(self.users.get_theme_override())