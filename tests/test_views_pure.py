#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纯视图渲染与契约测试：零数据库、零临时文件、零文件 IO 即可完成全部页面渲染。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ast
import dataclasses
import time
import unittest
from unittest import mock
from avbook.filtering import FilterSpec  # noqa: E402
from avbook.views import components, formatting, layout, links  # noqa: E402
from avbook.views.context import ActorContextVM, PanelLookup, ViewContext  # noqa: E402

import importlib as _importlib  # noqa: E402
vlist = _importlib.import_module("avbook.views.list_page")
vdetail = _importlib.import_module("avbook.views.detail_page")
vlists = _importlib.import_module("avbook.views.lists_page")
vsetting = _importlib.import_module("avbook.views.settings_page")

class PureComponentViewTests(unittest.TestCase):
    def test_esc(self):
        self.assertEqual(
            formatting.esc('<script>alert("x")&\'</script>'),
            "&lt;script&gt;alert(&quot;x&quot;)&amp;&#x27;&lt;/script&gt;",
        )
        self.assertEqual(formatting.esc(None), "")

    def test_tag_href_stays_in_panel(self):
        ctx = ViewContext(panel_lookup=PanelLookup(
            tag_by_name={(0, "颜射"): "t0:46", (0, "美尻"): "t0:57", (1, "顏射"): "t1:8"},
            item_by_tag={(0, "t0:46"): ("c5", "46"), (0, "t0:57"): ("c4", "57"), (1, "t1:8"): ("c2", "8")},
        ))
        # 本类别面板命中 → cN 参数
        self.assertEqual(links.tag_href("颜射", 0, ctx=ctx), "/tags?c5=46")
        self.assertEqual(links.tag_href("顏射", 1, ctx=ctx), "/tags/uncensored?c2=8")
        # 本类别面板没有的标签 → ?tag=名称（不再借用其他类别的 cN 值）
        self.assertEqual(links.tag_href("少女", 0, ctx=ctx), "/tags?tag=%E5%B0%91%E5%A5%B3")
        self.assertEqual(links.tag_href("內射", 1, ctx=ctx), "/tags/uncensored?tag=%E5%85%A7%E5%B0%84")
        # 别名 → 走本类别 canonical 的面板项
        self.assertEqual(links.tag_href("美尻", 0, ctx=ctx), "/tags?c4=57")

    def test_category_tabs_are_clean(self):
        spec = FilterSpec(mtype=0, c_params={"c1": ("23",)}, year="2025")
        html = components._tabs(spec, 0)
        for href in ('/tags', '/tags/uncensored', '/tags/western', '/tags/fc2', '/tags/anime'):
            self.assertIn(f'href="{href}"', html)
        self.assertNotIn("?", html)
        self.assertNotIn("c1=", html)
        self.assertNotIn("c10=", html)
        self.assertNotIn("c11=", html)


class PureViewContractTests(unittest.TestCase):
    """纯视图契约：ViewContext 无回调、views 无 IO/DB/config 依赖、无数据库环境毫秒级渲染全部页面。"""

    @staticmethod
    def _rich_ctx() -> ViewContext:
        return ViewContext(
            tag_id_to_name={"t0:23": "淫乱真实", "t0:145": "偷窥"},
            panel_lookup=PanelLookup(
                tag_by_name={(0, "淫乱真实"): "t0:23"},
                item_by_tag={(0, "t0:23"): ("c1", "23")},
                label_by_tag={(0, "t0:23"): "淫亂真實"},
                tid_by_value={(0, "23"): "t0:23"},
                tid_by_panel_val={(0, "c1", "23"): "t0:23"},
            ),
            fav_tag_ids=frozenset({"t0:23"}),
            giscus={"repo": "owner/repo", "repo_id": "R_1", "category": "General",
                    "category_id": "DIC_1", "theme": "light", "lang": "zh-CN",
                    "mapping": "specific", "term_prefix": "movie"},
        )

    @staticmethod
    def _render_all(ctx: ViewContext) -> list[str]:
        movie = {"id": "abc123", "number": "ABC-123", "title": "测试影片", "type": 0,
                 "release_date": "2025-01-01", "duration": 100, "score": 4.5}
        result = {"items": [movie], "page": 1, "has_next": False, "has_prev": False,
                  "total": 1, "meta": {}}
        actor_ctx = ActorContextVM(label_counts={"颜射": 1}, result_tag_counts={}, movie_count=3,
                                   type_counts={0: 2, 1: 1})
        detail_data = {
            "movie": movie, "tags": [{"tag_id": "t0:23", "name": "淫乱真实"}],
            "actors": [{"actor_id": "a1", "name": "演员A", "gender": 1}],
            "magnets": [], "preview_images": [], "related_actor": [], "related_relative": [],
            "play_sources": [], "mark": {}, "user_lists": [],
        }
        pages = [
            vlist.list_page(FilterSpec(mtype=0), result, base="/tags", ctx=ctx),
            vlist.list_page(FilterSpec(mtype=None, q="abc", base="/search"), result,
                            base="/search", search_heading="搜寻", ctx=ctx),
            vlist.list_page(FilterSpec(mtype=0, t_values=("p",)), result,
                            base="/actors/a1", actor={"actor_id": "a1", "name": "演员A"},
                            ctx=ctx, actor_ctx=actor_ctx),
            vlist.list_page(FilterSpec(mtype=None, maker_id="m1"), result,
                            base="/makers/m1", entity={"kind": "maker", "id": "m1",
                                                       "name": "片商A", "label": "片商"},
                            ctx=ctx),
            vdetail.detail_page("abc123", detail_data, ctx=ctx),
            vlists.lists_page([{"id": 1, "name": "清单A", "count": 1}], {"want": 1, "watched": 0},
                              fav_actors=[{"actor_id": "a1", "name": "演员A", "movie_count": 3}],
                              fav_entities=[], ctx=ctx),
            vlists.collection_page("want", "想看", [movie], 1, False, 1, "/lists/want", ctx=ctx),
            vlists.collection_page("custom", "自定义", [movie], 1, False, 1, "/lists/1",
                                   list_meta={"id": 1, "name": "自定义"}, ctx=ctx),
            vsetting.setting_page([{"label": "清单", "href": "/lists"}], [], [], [], ctx=ctx),
            vlist.ltx_page(result, ctx=ctx),
            vlist.not_found_page("abc999", "影片不存在", ctx=ctx),
            layout._footer(ctx=ctx),
            layout._nav(0, ctx=ctx),
        ]
        for html in pages:
            if "<!DOCTYPE" in html:
                assert "<html" in html and "</html>" in html
        return pages

    def test_view_context_fields_have_no_callables(self):
        for cls in (ViewContext, PanelLookup, ActorContextVM):
            for f in dataclasses.fields(cls):
                self.assertNotIn("Callable", str(f.type), f"{cls.__name__}.{f.name} 类型含回调")
            inst = cls()
            for f in dataclasses.fields(cls):
                self.assertFalse(callable(getattr(inst, f.name)),
                                 f"{cls.__name__}.{f.name} 字段值是 Callable")

    def test_views_package_has_no_io_db_or_config_imports(self):
        forbidden_modules = {"sqlite3", "db", "userdb", "config", "avbook.db", "avbook.userdb", "avbook.config"}
        for path in sorted((ROOT / "avbook" / "views").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".")[0]
                        self.assertFalse(alias.name in forbidden_modules or root in ("sqlite3",)
                                         or alias.name.startswith("avbook.db") or alias.name.startswith("avbook.userdb"),
                                         f"{path.name} 禁止 import {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    self.assertFalse(mod in forbidden_modules or mod.startswith("avbook.db")
                                     or mod.startswith("avbook.userdb"),
                                     f"{path.name} 禁止 from {mod} import ...")
                elif isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name) and node.func.id == "open":
                        self.fail(f"{path.name}:{node.lineno} 视图层禁止 open()")

    def test_render_all_pages_pure_and_fast_with_zero_io(self):
        ctx = self._rich_ctx()
        start = time.perf_counter()
        with mock.patch("builtins.open", side_effect=AssertionError("纯视图禁止读取文件")), \
                mock.patch("sqlite3.connect", side_effect=AssertionError("纯视图禁止连接数据库")):
            from avbook.views.context import default_context
            self.assertIsNotNone(default_context().panel_lookup)
            t0 = time.perf_counter()
            pages = self._render_all(ctx)
            render_elapsed = time.perf_counter() - t0
        total_elapsed = time.perf_counter() - start
        self.assertEqual(len(pages), 13)
        self.assertLess(render_elapsed, 0.5, f"纯视图渲染过慢: {render_elapsed:.4f}s")
        self.assertLess(total_elapsed, 1.0)

