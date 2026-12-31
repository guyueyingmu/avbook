#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""页面渲染与 HTTP 冒烟测试：标签面板隐藏不存在标签、ED2K 链接清理、空库与设置/收藏接口。"""
from __future__ import annotations

import sys
from pathlib import Path
import json
import sqlite3
import threading
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook import server  # noqa: E402
from avbook.views import components  # noqa: E402
from support import HttpFixtureCase, TempDbCase  # noqa: E402
from support import make_spec  # noqa: E402

import importlib as _importlib  # noqa: E402
vdetail = _importlib.import_module("avbook.views.detail_page")


class FixturePageHttpTests(TempDbCase):
    fixture = True

    def test_tags_panel_shows_only_existing_tags(self):
            state = make_spec(self.repo, {"type": "0"}, kind="")
            html = components._tags_panel(state, ctx=self.view_ctx())
            self.assertEqual(html.count(">偷窺</a>"), 1)
            self.assertEqual(html.count(">運動</a>"), 1)
            self.assertIn("淫亂真實", html)
            # 面板里存在但库中没有对应标签的项隐藏（点了必空）
            self.assertNotIn("熟女", html)

    def test_ed2k_url_strip_ltx_suffix(self):
            """ed2k 链接：文件名扩展名后的 %20LTX 去掉，文件名中间的 LTX 保留。"""
            con = sqlite3.connect(str(self.db_path))
            rows = [
                (10, "ed2k://|file|avfan06.com%40NGOD-054.mp4%20LTX|2592284162|"
                     "F7EB452C26B837C78F7E142C70ABD318|/",
                 "ed2k://|file|avfan06.com%40NGOD-054.mp4|2592284162|"
                 "F7EB452C26B837C78F7E142C70ABD318|/"),
                (11, "ed2k://|file|MIDE-786.MKV%20LTX|7453772142|"
                     "95E1E57BA1CC6CCEB348FDCB56D8E87C|/",
                 "ed2k://|file|MIDE-786.MKV|7453772142|"
                 "95E1E57BA1CC6CCEB348FDCB56D8E87C|/"),
                (12, "ed2k://|file|avfan08.com%40MIDE-581_restored.mp4%20LTX|1|AA|/",
                 "ed2k://|file|avfan08.com%40MIDE-581_restored.mp4|1|AA|/"),
                # 扩展名之前/中间的 LTX 不动
                (13, "ed2k://|file|SNIS-665%20LTX_restored.mp4|1|BB|/",
                 "ed2k://|file|SNIS-665%20LTX_restored.mp4|1|BB|/"),
                (14, "ed2k://|file|avfan07.com%40ipzz-153_restored%20LTX_chf3_prob4.mp4|1|CC|/",
                 "ed2k://|file|avfan07.com%40ipzz-153_restored%20LTX_chf3_prob4.mp4|1|CC|/"),
            ]
            names = {
                10: "avfan06.com@NGOD-054.mp4 LTX",
                11: "MIDE-786.MKV LTX",
                12: "avfan08.com@MIDE-581_restored.mp4 LTX",
                13: "SNIS-665 LTX_restored.mp4",
                14: "avfan07.com@ipzz-153_restored LTX_chf3_prob4.mp4",
            }
            con.executemany(
                "INSERT INTO magnets (movie_id, seq, type, name, hash, size, cnsub, hd, "
                "files_count, created_at, url, pikpak_url, tags_json, locked, source) "
                "VALUES ('abc123', ?, 'ed2k', ?, ?, 1, 0, 0, 1, '2026-01-01', ?, NULL, '[]', 0, 'app')",
                [(seq, names[seq], f"H{seq}", raw) for seq, raw, _ in rows])
            con.commit()
            con.close()
            got = {m["seq"]: m["url"] for m in self.repo.get_magnets("abc123")}
            for seq, _, want in rows:
                self.assertEqual(got[seq], want, seq)
            # 显示文件名同步去掉 LTX 后缀；ed2k 仅文件名套 <a> 链接，标签在链接外
            items = {m["seq"]: m for m in self.repo.get_magnets("abc123")}
            self.assertEqual(items[10]["name"], "avfan06.com@NGOD-054.mp4")
            self.assertEqual(items[13]["name"], "SNIS-665 LTX_restored.mp4")
            h10 = vdetail._magnet_item(items[10], 0)
            self.assertIn(
                '<a href="ed2k://|file|avfan06.com%40NGOD-054.mp4|2592284162|'
                'F7EB452C26B837C78F7E142C70ABD318|/" title="点击唤起 ED2K 客户端；右键点击可复制链接地址">'
                '<span class="name" title="avfan06.com@NGOD-054.mp4">avfan06.com@NGOD-054.mp4</span></a>'
                '<div class="tags">', h10)
            self.assertNotIn("mp4 LTX", h10)

class EmptyDbPageTests(TempDbCase):
    fixture = False

    def test_tags_panel_on_empty_db_hides_all_tag_items(self):
            state = make_spec(self.repo, {"type": "0"}, kind="")
            # 空库：所有面板项都找不到对应标签 → 全部隐藏（只剩「基本/年份/时长」等非标签项）
            html = components._tags_panel(state, ctx=self.view_ctx())
            self.assertNotIn("偷窺", html)
            self.assertNotIn("淫亂真實", html)
            self.assertIn("基本", html)

    def test_http_smoke(self):
            self.users.ensure_schema()
            httpd = server.Server(("127.0.0.1", 0), self.app)
            port = httpd.server_address[1]
            old_log = server.Handler.log_message
            server.Handler.log_message = lambda self, *a, **k: None  # 测试时静音访问日志
            t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with urllib.request.urlopen(base + "/api/status", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(data["db"], "javdb.db")
                self.assertEqual(data["types"], {"0": 0, "1": 0, "2": 0, "3": 0, "4": 0})
                for path in ("/tags?c10=1", "/", "/search?q=x", "/lists", "/setting", "/ltx"):
                    with urllib.request.urlopen(base + path, timeout=5) as r:
                        self.assertEqual(r.status, 200, path)
                        self.assertTrue(r.read())
                # 搜索页：标签类参数被忽略（不再出现标签 chip）
                with urllib.request.urlopen(
                        base + "/search?q=x&c1=23&ex=%E5%B7%A8%E4%B9%B3&tag=abc", timeout=5) as r:
                    page = r.read().decode("utf-8")
                self.assertNotIn("extra-tag", page)
                # 演员页：保留标签芯片面板（t 参数）
                with urllib.request.urlopen(base + "/actors/abc123", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    page = r.read().decode("utf-8")
                self.assertIn("actor-tags", page)
                with urllib.request.urlopen(base + "/theme.css", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    css = r.read().decode("utf-8")
                self.assertTrue(css.startswith(":root{"))
                self.assertIn("--primary:", css)

                # 导航栏设置：默认项目 → 保存新项目 → 页面导航渲染生效
                with urllib.request.urlopen(base + "/api/settings/navbar", timeout=5) as r:
                    data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(data["data"]["items"], [{"label": "清单", "href": "/lists"}])
                req = urllib.request.Request(
                    base + "/api/settings/navbar/save",
                    data=json.dumps({"items": [
                        {"label": "清单", "href": "/lists"},
                        {"label": "首页", "href": "/tags"},
                    ]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=5) as r:
                    saved = json.loads(r.read().decode("utf-8"))
                self.assertTrue(saved["ok"])
                self.assertEqual(len(saved["data"]["items"]), 2)
                with urllib.request.urlopen(base + "/setting", timeout=5) as r:
                    page = r.read().decode("utf-8")
                self.assertIn("导航栏项目", page)
                self.assertIn('data-navbar-editor', page)
                self.assertIn("列表工具栏快捷按钮", page)
                self.assertIn('data-toolbar-editor', page)
                with urllib.request.urlopen(base + "/api/settings/toolbar", timeout=5) as r:
                    tdata = json.loads(r.read().decode("utf-8"))
                self.assertEqual(tdata["data"]["items"], [{"label": "LTX破解", "href": "/tags?c7=390"}])
                req_tb = urllib.request.Request(
                    base + "/api/settings/toolbar/save",
                    data=json.dumps({"items": [{"label": "测试", "href": "/tags?c7=390"}]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req_tb, timeout=5) as r:
                    tsaved = json.loads(r.read().decode("utf-8"))
                self.assertEqual(tsaved["data"]["items"], [{"label": "测试", "href": "/tags?c7=390"}])
                with urllib.request.urlopen(base + "/tags?c10=1", timeout=5) as r:
                    tpage = r.read().decode("utf-8")
                self.assertIn('href="/tags?c7=390">测试</a>', tpage)

                # 我喜欢的标签：GET 默认空 → POST 保存 → 设置页/列表页生效
                with urllib.request.urlopen(base + "/api/settings/favorite_tags", timeout=5) as r:
                    fdata = json.loads(r.read().decode("utf-8"))
                self.assertEqual(fdata["data"]["items"], [])
                con = sqlite3.connect(str(self.db_path))
                try:
                    con.execute(
                        "INSERT INTO tags (tag_id, type, name, movie_count) VALUES ('t0:23', 0, '淫乱真实', 0)")
                    con.execute(
                        "INSERT INTO panel_items (type, param, value, label, tag_id, sort) "
                        "VALUES (0, 'c1', '23', '淫亂真實', 't0:23', 0)")
                    con.commit()
                finally:
                    con.close()
                self.repo.query_cache.clear()
                req_fav = urllib.request.Request(
                    base + "/api/settings/favorite_tags/save",
                    data=json.dumps({"tag_ids": ["t0:23", "t0:23"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req_fav, timeout=5) as r:
                    fsaved = json.loads(r.read().decode("utf-8"))
                self.assertEqual(fsaved["data"]["items"],
                                 [{"tag_id": "t0:23", "tag_name": "淫乱真实"}])
                with urllib.request.urlopen(base + "/setting", timeout=5) as r:
                    spage = r.read().decode("utf-8")
                self.assertIn("data-fav-tags-editor", spage)
                self.assertIn('id="fav-tag-modal"', spage)
                self.assertIn('data-fav-tag-id="t0:23"', spage)
                with urllib.request.urlopen(base + "/tags?c10=1", timeout=5) as r:
                    fav_page = r.read().decode("utf-8")
                self.assertIn('class="tag is-favorite" href="/tags?c1=23&amp;c10=1"', fav_page)
                # 未知标签保存报错
                req_bad = urllib.request.Request(
                    base + "/api/settings/favorite_tags/save",
                    data=json.dumps({"tag_ids": ["t0:no-such"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST")
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req_bad, timeout=5)
                self.assertEqual(cm.exception.code, 400)
                with urllib.request.urlopen(base + "/tags?c10=1", timeout=5) as r:
                    page = r.read().decode("utf-8")
                self.assertIn('>首页</a>', page)
                self.assertIn('href="/setting"', page)
                self.assertIn('class="navbar-end"', page)
                self.assertIn(">设置</a>", page)
            finally:
                server.Handler.log_message = old_log
                httpd.shutdown()
                httpd.server_close()
                t.join(timeout=5)


class ImageProxyHttpTests(HttpFixtureCase):
    """图片代理缓存头：真实图片可长缓存，抓取失败的占位图必须 no-store。"""

    def test_placeholder_image_not_long_cached(self):
        from avbook import images
        orig = images.fetch_image
        try:
            images.fetch_image = lambda u, cache_dir=None: (images.PLACEHOLDER_SVG, images.PLACEHOLDER_CT)
            st, hdrs, body = self.request("/img?u=https://tp.mllsh.com/a.jpg")
            self.assertEqual(st, 200)
            self.assertEqual(hdrs.get("Content-Type"), images.PLACEHOLDER_CT)
            self.assertEqual(hdrs.get("Cache-Control"), "no-store")
            self.assertEqual(body, images.PLACEHOLDER_SVG)

            real = b"\xff\xd8\xff\xe0" + b"0" * 32
            images.fetch_image = lambda u, cache_dir=None: (real, "image/jpeg")
            st, hdrs, body = self.request("/img?u=https://tp.mllsh.com/a.jpg")
            self.assertEqual(st, 200)
            self.assertEqual(hdrs.get("Cache-Control"), "public, max-age=604800")
            self.assertEqual(body, real)
        finally:
            images.fetch_image = orig


class ThemeSettingsHttpTests(HttpFixtureCase):
    """设置页主题接口：保存/重置/生效，/theme.css 与评论区深浅跟随。"""

    def test_theme_save_reset_and_apply(self):
        self.users.ensure_schema()
        st, _h, body = self.request("/api/settings/theme")
        self.assertEqual(st, 200)
        data = json.loads(body)["data"]
        self.assertEqual(data["preset"], "default")
        self.assertEqual(data["source"], "config")
        self.assertEqual([p["id"] for p in data["presets"]], ["default", "dark", "pornhub", "pornhub_light"])
        st, _h, css = self.request("/theme.css")
        self.assertIn("--bg:#eeeeeb", css)
        self.assertIn("color-scheme:light", css)

        # 保存 pornhub + 自定义主色（空值/非法值/未知键被忽略）
        st, _h, body = self.request("/api/settings/theme/save", method="POST", json_body={
            "preset": "pornhub",
            "overrides": {"primary": "#ff6600", "bg": "", "card": "bad;", "nav": "#ff0000"},
        })
        self.assertEqual(st, 200)
        saved = json.loads(body)["data"]
        self.assertEqual(saved["preset"], "pornhub")
        self.assertEqual(saved["source"], "userdb")
        self.assertEqual(saved["overrides"], {"primary": "#ff6600"})
        self.assertEqual(saved["effective"]["primary"], "#ff6600")
        self.assertEqual(saved["effective"]["bg"], "#1a1a1a")
        self.assertEqual(saved["effective_hex"], {"primary": "#ff6600", "bg": "#1a1a1a", "card": "#252525"})
        st, _h, css = self.request("/theme.css")
        self.assertIn("--primary:#ff6600", css)
        self.assertIn("--bg:#1a1a1a", css)
        self.assertIn("--nav:#121212", css)
        self.assertIn("color-scheme:dark", css)
        # 详情页评论区跟随深色主题
        st, _h, page = self.request("/v/m00000")
        self.assertIn('data-theme="dark"', page)
        # 设置页显示当前来源、选中预设与覆盖值，重置按钮可用
        st, _h, page = self.request("/setting")
        self.assertIn("data-theme-editor", page)
        self.assertIn('value="pornhub" checked', page)
        self.assertIn("站点设置（已覆盖 config.toml 的 [theme]）", page)
        self.assertIn('value="#ff6600"', page)
        self.assertIn('data-theme-color-picker value="#ff6600"', page)
        self.assertNotIn("data-theme-reset disabled", page)

        # 非法预设报错 400
        st, _h, body = self.request("/api/settings/theme/save", method="POST", json_body={"preset": "nope"})
        self.assertEqual(st, 400)

        # 选默认浅色（保存覆盖）→ 立即变浅色，评论区回到 light
        st, _h, body = self.request("/api/settings/theme/save", method="POST",
                                    json_body={"preset": "default", "overrides": {}})
        self.assertEqual(st, 200)
        st, _h, css = self.request("/theme.css")
        self.assertIn("--bg:#eeeeeb", css)
        self.assertIn("color-scheme:light", css)
        st, _h, page = self.request("/v/m00000")
        self.assertIn('data-theme="light"', page)

        # 恢复跟随 config.toml → 清除覆盖
        st, _h, body = self.request("/api/settings/theme/reset", method="POST", json_body={})
        self.assertEqual(st, 200)
        data = json.loads(body)["data"]
        self.assertEqual(data["source"], "config")
        self.assertEqual(data["preset"], "default")
        self.assertIsNone(self.users.get_theme_override())
        st, _h, page = self.request("/setting")
        self.assertIn("data-theme-reset disabled", page)
