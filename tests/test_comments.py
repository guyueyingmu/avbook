#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""评论区（giscus）测试：配置优先级/开关/term、详情页评论区块渲染与脚本引用。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook import config, giscus  # noqa: E402
from support import HttpFixtureCase  # noqa: E402


def _clean_giscus_env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("JAVDB_GISCUS_")}


class GiscusSettingsTests(unittest.TestCase):
    def test_default_on_without_any_config(self):
        """没配 config.toml 也要能用：内置默认值直接生效（本项目讨论仓库 guyueyingmu/avbookcomment）。"""
        conf = giscus.settings({})
        self.assertIsNotNone(conf)
        for key in ("repo", "repo_id", "category", "category_id"):
            self.assertEqual(conf[key], giscus.DEFAULTS[key])
        self.assertEqual(conf["theme"], "light")
        self.assertEqual(conf["lang"], "zh-CN")
        self.assertEqual(conf["mapping"], "specific")
        self.assertEqual(conf["term_prefix"], "movie")

    def test_config_overrides_defaults_per_field(self):
        conf = giscus.settings({"repo": "owner/repo", "theme": "dark_dimmed"})
        self.assertEqual(conf["repo"], "owner/repo")
        self.assertEqual(conf["theme"], "dark_dimmed")
        self.assertEqual(conf["repo_id"], giscus.DEFAULTS["repo_id"])

    def test_enabled_false_turns_off(self):
        for off in (False, "false", "0", "off", "no", "FALSE"):
            self.assertIsNone(giscus.settings({"enabled": off}), off)

    def test_enabled_true_keeps_on(self):
        for on in (True, "true", "1", "", None):
            self.assertIsNotNone(giscus.settings({"enabled": on}), on)

    def test_blank_required_field_falls_back_to_default(self):
        conf = giscus.settings({"repo": "   ", "repo_id": "", "category_id": ""})
        self.assertEqual(conf["repo"], giscus.DEFAULTS["repo"])
        self.assertEqual(conf["repo_id"], giscus.DEFAULTS["repo_id"])
        self.assertEqual(conf["category_id"], giscus.DEFAULTS["category_id"])

    def test_env_does_not_read_config(self):
        with mock.patch.object(giscus.config, "giscus_config",
                               side_effect=AssertionError("不该读配置")):
            self.assertEqual(giscus.settings({})["repo"], giscus.DEFAULTS["repo"])
            self.assertEqual(giscus.settings({"repo": "owner/repo"})["repo"], "owner/repo")

    def test_term_for(self):
        self.assertEqual(giscus.term_for("abc123"), "movie:abc123")
        self.assertEqual(giscus.term_for(" mOzJdr "), "movie:mOzJdr")
        self.assertEqual(giscus.term_for(""), "")
        self.assertEqual(giscus.term_for(None), "")


class GiscusConfigFileTests(unittest.TestCase):
    def test_toml_section_and_env_priority(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text(
                '[site]\ntarget_base = "https://x.example"\n'
                '[giscus]\nrepo = "from/toml"\ntheme = "dark_dimmed"\n',
                encoding="utf-8")
            with mock.patch.dict(os.environ, _clean_giscus_env(), clear=True):
                conf = config.giscus_config(p)
                self.assertEqual(conf["repo"], "from/toml")
                self.assertEqual(conf["theme"], "dark_dimmed")
                self.assertEqual(conf["repo_id"], "")
                self.assertEqual(conf["enabled"], "")
                merged = giscus.settings(config_path=p)
                self.assertIsNotNone(merged)
                self.assertEqual(merged["repo"], "from/toml")
                self.assertEqual(merged["repo_id"], giscus.DEFAULTS["repo_id"])
            with mock.patch.dict(os.environ, {"JAVDB_GISCUS_REPO": "from/env",
                                              "JAVDB_GISCUS_ENABLED": "0"}):
                conf = config.giscus_config(p)
                self.assertEqual(conf["repo"], "from/env")
                self.assertEqual(conf["enabled"], "0")
                self.assertIsNone(giscus.settings(config_path=p))

    def test_toml_enabled_false_disables(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text("[giscus]\nenabled = false\n", encoding="utf-8")
            with mock.patch.dict(os.environ, _clean_giscus_env(), clear=True):
                self.assertIsNone(giscus.settings(config_path=p))

    def test_giscus_theme_follows_dark_site_theme(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme]\npreset = "pornhub"\n', encoding="utf-8")
            with mock.patch.dict(os.environ, _clean_giscus_env(), clear=True):
                self.assertEqual(giscus.settings(config_path=p)["theme"], "dark")
            # [giscus] 显式写了 theme 时以显式值为准
            p.write_text('[theme]\npreset = "pornhub"\n[giscus]\ntheme = "light"\n', encoding="utf-8")
            with mock.patch.dict(os.environ, _clean_giscus_env(), clear=True):
                self.assertEqual(giscus.settings(config_path=p)["theme"], "light")
            # 默认浅色主题仍为 light
            p.write_text("", encoding="utf-8")
            with mock.patch.dict(os.environ, _clean_giscus_env(), clear=True):
                self.assertEqual(giscus.settings(config_path=p)["theme"], "light")
            # 设置页主题覆盖优先于 config.toml 决定默认深浅
            with mock.patch.dict(os.environ, _clean_giscus_env(), clear=True):
                self.assertEqual(
                    giscus.settings(config_path=p, theme_override={"preset": "pornhub", "overrides": {}})["theme"],
                    "dark")
                self.assertEqual(
                    giscus.settings(config_path=p, theme_override={"preset": "default", "overrides": {}})["theme"],
                    "light")

    def test_missing_or_broken_toml_falls_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            with mock.patch.dict(os.environ, _clean_giscus_env(), clear=True):
                self.assertEqual(giscus.settings(config_path=p)["repo"], giscus.DEFAULTS["repo"])
            broken = Path(td) / "broken.toml"
            broken.write_text("[giscus\nrepo = ", encoding="utf-8")
            with mock.patch.dict(os.environ, _clean_giscus_env(), clear=True):
                self.assertEqual(giscus.settings(config_path=broken)["repo"], giscus.DEFAULTS["repo"])


class DetailCommentSectionTests(HttpFixtureCase):
    def setUp(self):
        super().setUp()
        self._env_patch = mock.patch.dict(os.environ, _clean_giscus_env(), clear=True)
        self._env_patch.start()

    def tearDown(self):
        self._env_patch.stop()
        super().tearDown()

    def test_detail_page_renders_comment_box_with_defaults(self):
        st, _h, body = self.request("/v/m00000")
        self.assertEqual(st, 200)
        self.assertIn('id="comment-section"', body)
        self.assertIn('id="comment-box"', body)
        self.assertIn('data-term="movie:m00000"', body)
        self.assertIn(f'data-repo="{giscus.DEFAULTS["repo"]}"', body)
        self.assertIn(f'data-repo-id="{giscus.DEFAULTS["repo_id"]}"', body)
        self.assertIn(f'data-category-id="{giscus.DEFAULTS["category_id"]}"', body)
        self.assertIn('data-mapping="specific"', body)
        self.assertIn('data-theme="light"', body)
        self.assertIn('data-lang="zh-CN"', body)
        self.assertIn('property="og:description"', body)
        self.assertIn('/static/comments.js', body)
        # 每部影片 term 不同
        st2, _h2, body2 = self.request("/v/m00001")
        self.assertEqual(st2, 200)
        self.assertIn('data-term="movie:m00001"', body2)

    def test_config_toml_overrides_giscus_fields(self):
        (self.tmp / "config.toml").write_text(
            '[giscus]\nrepo = "me/comments"\ntheme = "dark_dimmed"\n', encoding="utf-8")
        st, _h, body = self.request("/v/m00000")
        self.assertEqual(st, 200)
        self.assertIn('data-repo="me/comments"', body)
        self.assertIn('data-theme="dark_dimmed"', body)
        self.assertIn(f'data-repo-id="{giscus.DEFAULTS["repo_id"]}"', body)

    def test_disabled_comments_omit_section_and_script(self):
        (self.tmp / "config.toml").write_text("[giscus]\nenabled = false\n", encoding="utf-8")
        st, _h, body = self.request("/v/m00000")
        self.assertEqual(st, 200)
        self.assertNotIn('id="comment-box"', body)
        self.assertNotIn('id="comment-section"', body)
        self.assertNotIn("/static/comments.js", body)


class CommentScriptTests(unittest.TestCase):
    def test_comments_js_has_fallback_and_login_return(self):
        js = (ROOT / "avbook" / "static" / "comments.js").read_text(encoding="utf-8")
        self.assertIn("https://giscus.app/client.js", js)
        self.assertIn("TIMEOUT_MS", js)
        self.assertIn("giscus-session", js)
        self.assertIn('searchParams.get("giscus")', js)
        self.assertIn("iframe.giscus-frame", js)
        self.assertIn("data-term", js)
        self.assertIn("use strict", js)


if __name__ == "__main__":
    unittest.main()
