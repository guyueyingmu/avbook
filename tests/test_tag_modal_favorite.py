#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""详情页标签编辑弹窗（我喜欢的标签快捷分组 + 自动保存）与前端模块化静态资源测试。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import HttpFixtureCase, TempDbCase  # noqa: E402

import importlib as _importlib  # noqa: E402

from avbook.services import catalog as catalog_svc  # noqa: E402
from avbook.services import presenter  # noqa: E402

detail_view = _importlib.import_module("avbook.views.detail_page")


class TagModalFavoriteTests(TempDbCase):
    fixture = True

    def test_favorite_tags_group_in_detail_modal(self):
        # 当前类别（type 0）的喜欢标签 t0:23 在影片 abc123 基座里；t0:145 不在基座里（checked=False）
        # 另一类别 t1:8 不应出现在当前影片的弹窗候选中
        self.users.save_favorite_tags([
            {"tag_id": "t0:23", "tag_name": "淫乱真实"},
            {"tag_id": "t0:145", "tag_name": "偷窥"},
            {"tag_id": "t1:8", "tag_name": "顏射"},
        ])
        vm = catalog_svc.detail_view("abc123", app=self.app)
        fav = vm.data["tag_edit"]["favorite_tags"]
        self.assertEqual([x["tag_id"] for x in fav], ["t0:23", "t0:145"])
        by_id = {x["tag_id"]: x for x in fav}
        self.assertTrue(by_id["t0:23"]["checked"])
        self.assertTrue(by_id["t0:23"]["base"])
        self.assertFalse(by_id["t0:145"]["checked"])
        self.assertFalse(by_id["t0:145"]["base"])
        self.assertEqual(by_id["t0:23"]["label"], "淫乱真实")

        html = detail_view.detail_page("abc123", vm.data, ctx=presenter.build_view_context(self.app))
        self.assertIn("tag-modal-fav", html)
        self.assertIn("我喜欢的标签", html)
        self.assertIn('data-tag-save-status', html)
        # 旧版「保存」按钮已移除（改为勾选即自动保存）
        self.assertNotIn("data-tag-save>", html)
        # 顶部快捷分组与下方分类分组中的同名标签都带 data-tag-id，前端按 tag-id 同步勾选
        self.assertGreaterEqual(html.count('data-tag-id="t0:23"'), 2)
        # 喜欢但不在本片基座里的标签：未勾选、非基座
        self.assertIn('data-tag-id="t0:145" data-initial="0" data-base="0"', html)
        # 其它类别的喜欢标签不出现
        self.assertNotIn('data-tag-id="t1:8"', html)

    def test_favorite_tags_resolve_after_main_db_tag_id_change(self):
        # 主库重建后旧 tag_id 失效：按保存的 tag_name 回退解析到新 tag_id
        self.users.save_favorite_tags([{"tag_id": "t0:old999", "tag_name": "淫乱真实"}])
        vm = catalog_svc.detail_view("abc123", app=self.app)
        fav = vm.data["tag_edit"]["favorite_tags"]
        self.assertEqual([x["tag_id"] for x in fav], ["t0:23"])
        self.assertTrue(fav[0]["checked"])

    def test_modal_absent_when_no_categories_and_no_favorite(self):
        vm = catalog_svc.detail_view("abc123", app=self.app)
        self.assertEqual(vm.data["tag_edit"]["favorite_tags"], [])
        html = detail_view.detail_page("abc123", vm.data, ctx=presenter.build_view_context(self.app))
        # 有分类候选时弹窗仍正常渲染，且不含喜欢标签分组
        self.assertIn('id="tag-edit-modal"', html)
        self.assertNotIn("tag-modal-fav", html)


class FrontendModuleAssetsTests(HttpFixtureCase):
    def test_pages_reference_modular_scripts(self):
        st, _h, body = self.request("/v/m00000")
        self.assertEqual(st, 200)
        self.assertIn('/static/core.js', body)
        self.assertIn('/static/lists.js', body)
        self.assertIn('/static/detail.js', body)
        self.assertNotIn('/static/app.js', body)

        st, _h, body = self.request("/tags")
        self.assertEqual(st, 200)
        self.assertIn('/static/core.js', body)
        self.assertIn('/static/list.js', body)
        self.assertIn('/static/lists.js', body)

        st, _h, body = self.request("/lists")
        self.assertEqual(st, 200)
        self.assertIn('/static/core.js', body)
        self.assertIn('/static/lists.js', body)

        st, _h, body = self.request("/setting")
        self.assertEqual(st, 200)
        self.assertIn('/static/core.js', body)
        self.assertIn('/static/settings.js', body)

    def test_static_js_modules_served(self):
        for name in ("core.js", "list.js", "lists.js", "tag_queue.js", "detail.js", "settings.js"):
            st, headers, body = self.request(f"/static/{name}")
            self.assertEqual(st, 200, name)
            self.assertIn("javascript", headers.get("Content-Type", ""), name)
            text = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
            self.assertIn("use strict", text, name)

    def test_auto_save_queue_has_error_guard_and_state_reset(self):
        js = (ROOT / "avbook" / "static" / "detail.js").read_text(encoding="utf-8")
        queue_js = (ROOT / "avbook" / "static" / "tag_queue.js").read_text(encoding="utf-8")
        # 队列逻辑在 tag_queue.js（node --test tests/js 覆盖行为）：
        # 串行链 + catch 兜底 + 弹窗重开时重置状态 + 过期勾选跳过
        self.assertIn("chain = chain.then", queue_js)
        self.assertIn(".catch(function (err) {", queue_js)
        self.assertIn("if (pending !== 0) return false;", queue_js)
        self.assertIn("if (desired[tid].seq !== mySeq) return null;", queue_js)
        # detail.js 只做 DOM 适配：接入队列并展示保存状态
        self.assertIn("AV.TagQueue.createTagSaveQueue", js)
        self.assertIn("tagQueue.resetIfIdle()", js)
        self.assertIn("data-tag-save-status", js)
        core = (ROOT / "avbook" / "static" / "core.js").read_text(encoding="utf-8")
        self.assertIn('headers: { "Content-Type": "application/json" }', core)
        self.assertIn("window.AVBook", core)
