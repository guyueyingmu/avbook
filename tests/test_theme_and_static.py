#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主题配置、CSS 变量默认值一致性、taxonomy 静态校验与图片域名白名单测试。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import re
import tempfile
from avbook import config  # noqa: E402
from avbook import images  # noqa: E402
from avbook import taxonomy  # noqa: E402


class ConfigThemeTests(unittest.TestCase):
    def test_clean_color(self):
            self.assertEqual(config._clean_color("#abc"), "#abc")
            self.assertEqual(config._clean_color(" #A1B2C3 "), "#A1B2C3")
            self.assertEqual(config._clean_color("rgba(10, 20, 30, .5)"), "rgba(10, 20, 30, .5)")
            self.assertEqual(config._clean_color("rebeccapurple"), "rebeccapurple")
            for bad in ("", "#12", "red;}body{display:none", "url(http://x)", "expression(1)", 123, None):
                self.assertEqual(config._clean_color(bad), "", bad)

    def test_theme_defaults_and_override(self):
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "config.toml"
                p.write_text("", encoding="utf-8")
                css = config.theme_css(config_path=p)
                self.assertIn("--primary:#3273dc", css)
                self.assertIn("--nav-text:#ffffff", css)
                p.write_text(
                    '[theme]\nprimary = "#e64980"\nbg = "bad; } body{display:none"',
                    encoding="utf-8",
                )
                css = config.theme_css(config_path=p)
                self.assertIn("--primary:#e64980", css)
                self.assertIn("--bg:#eeeeeb", css)
    def test_style_root_defaults_match_theme_defaults(self):
        css = (ROOT / "avbook" / "static" / "style.css").read_text(encoding="utf-8")
        m = re.search(r":root\s*\{(.*?)\}", css, re.S)
        self.assertIsNotNone(m)
        decls = {k: v.strip() for k, v in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", m.group(1))}
        for key, default_val in config.THEME_DEFAULTS.items():
            var_name = config.THEME_CSS_VARS[key]
            self.assertEqual(decls.get(var_name), default_val, f"{key} 默认值与 style.css {var_name} 不一致")
        for key, default_val in config.THEME_TOKEN_DEFAULTS.items():
            var_name = config.THEME_TOKEN_CSS_VARS[key]
            self.assertEqual(decls.get(var_name), default_val, f"{key} 默认值与 style.css {var_name} 不一致")
        self.assertNotIn("--blue", css)

    def test_preset_dark(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme]\npreset = "dark"\n', encoding="utf-8")
            css = config.theme_css(config_path=p)
            self.assertIn("--bg:#1a1a1a", css)
            self.assertIn("--card:#252525", css)
            self.assertIn("--card-2:#2e2e2e", css)
            self.assertIn("--primary:#3e8ed0", css)
            self.assertIn("--link:#5aa9e6", css)
            self.assertIn("--radius:6px", css)
            self.assertIn("color-scheme:dark", css)
            self.assertTrue(config.theme_is_dark(p))
            self.assertEqual(config.theme_preset(p), "dark")
            self.assertEqual(config.THEME_PRESET_LABELS["dark"], "JavDB 深色")
            # 预设之上显式键覆盖
            p.write_text('[theme]\npreset = "dark"\nprimary = "#ff0000"\n', encoding="utf-8")
            css = config.theme_css(config_path=p)
            self.assertIn("--primary:#ff0000", css)
            self.assertIn("--bg:#1a1a1a", css)

    def test_preset_pornhub_light(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme]\npreset = "pornhub_light"\n', encoding="utf-8")
            css = config.theme_css(config_path=p)
            # 以 default（JavDB 浅色）为底：背景/卡片/文字/边框/圆角/阴影等与默认浅色完全一致
            self.assertIn("--bg:#eeeeeb", css)
            self.assertIn("--card:#ffffff", css)
            self.assertIn("--card-2:#f5f5f5", css)
            self.assertIn("--tag-bg:#e2e2e2", css)
            self.assertIn("--nav:#0a0a0a", css)
            self.assertIn("--footer:#363636", css)
            self.assertIn("--radius:0px", css)
            self.assertIn("--shadow:none", css)
            # 仅蓝色系换成 Pornhub 橙色（橙底黑字 + 浅橙 hover，与深色 pornhub 同一套强调色）
            self.assertIn("--primary:#ff9000", css)
            self.assertIn("--primary-dark:#e07d00", css)
            self.assertIn("--info:#ff9000", css)
            self.assertIn("--info-dark:#e07d00", css)
            self.assertIn("--link:#ff9000", css)
            self.assertIn("--on-primary:#000000", css)
            self.assertIn("--hover:#ffb347", css)
            self.assertIn("color-scheme:light", css)
            self.assertFalse(config.theme_is_dark(p))
            self.assertEqual(config.theme_preset(p), "pornhub_light")
            self.assertEqual(config.THEME_PRESET_LABELS["pornhub_light"], "Pornhub 浅色")
            # 其余键与默认浅色（THEME_DEFAULTS / THEME_TOKEN_DEFAULTS）完全相同
            base = {**config.THEME_DEFAULTS, **config.THEME_TOKEN_DEFAULTS}
            ph = config.THEME_PRESETS["pornhub_light"]
            for key, val in base.items():
                if key not in ("primary", "primary_dark", "info", "info_dark",
                               "link", "on_primary", "hover"):
                    self.assertEqual(ph.get(key, val), val, key)
            # 预设之上显式键覆盖
            p.write_text('[theme]\npreset = "pornhub_light"\nprimary = "#ff0000"\n', encoding="utf-8")
            css = config.theme_css(config_path=p)
            self.assertIn("--primary:#ff0000", css)
            self.assertIn("--bg:#eeeeeb", css)

    def test_preset_pornhub_and_explicit_override(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme]\npreset = "pornhub"\n', encoding="utf-8")
            css = config.theme_css(config_path=p)
            # 以 dark 为底：背景/卡片/圆角/阴影等与 dark 完全一致
            self.assertIn("--bg:#1a1a1a", css)
            self.assertIn("--card:#252525", css)
            self.assertIn("--card-2:#2e2e2e", css)
            self.assertIn("--nav:#121212", css)
            self.assertIn("--radius:6px", css)
            self.assertIn("--scrim:rgba(0, 0, 0, .65)", css)
            # 仅蓝色系换成橙色（橙底黑字 + 浅橙 hover）
            self.assertIn("--primary:#ff9000", css)
            self.assertIn("--primary-dark:#e07d00", css)
            self.assertIn("--info:#ff9000", css)
            self.assertIn("--info-dark:#e07d00", css)
            self.assertIn("--link:#ff9000", css)
            self.assertIn("--on-primary:#000000", css)
            self.assertIn("--hover:#ffb347", css)
            self.assertIn("color-scheme:dark", css)
            self.assertTrue(config.theme_is_dark(p))
            self.assertEqual(config.theme_preset(p), "pornhub")
            # 其余颜色键与 dark 预设完全相同
            dark = config.THEME_PRESETS["dark"]
            ph = config.THEME_PRESETS["pornhub"]
            for key in dark:
                if key not in ("primary", "primary_dark", "info", "info_dark",
                               "link", "on_primary", "hover"):
                    self.assertEqual(ph[key], dark[key], key)
            # 预设之上显式键覆盖
            p.write_text('[theme]\npreset = "pornhub"\nprimary = "#ff0000"\nradius = "2px"\n', encoding="utf-8")
            css = config.theme_css(config_path=p)
            self.assertIn("--primary:#ff0000", css)
            self.assertIn("--radius:2px", css)
            self.assertIn("--bg:#1a1a1a", css)
            self.assertEqual(config.theme_colors(p)["card_2"], "#2e2e2e")

    def test_default_preset_rollback_and_light_scheme(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme]\npreset = "default"\n', encoding="utf-8")
            css = config.theme_css(config_path=p)
            self.assertIn("--bg:#eeeeeb", css)
            self.assertIn("--primary:#3273dc", css)
            self.assertIn("--radius:0px", css)
            self.assertIn("color-scheme:light", css)
            self.assertFalse(config.theme_is_dark(p))
            self.assertEqual(config.theme_preset(p), "default")

    def test_invalid_preset_and_tokens_fall_back(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text(
                '[theme]\npreset = "nope"\nradius = "4px; } body{display:none"\n'
                'shadow = "url(http://x)"\nscrim = "bad; color:red"\n',
                encoding="utf-8",
            )
            css = config.theme_css(config_path=p)
            self.assertEqual(config.theme_preset(p), "default")
            self.assertIn("--bg:#eeeeeb", css)
            self.assertIn("--radius:0px", css)
            self.assertIn(f"--shadow:{config.THEME_TOKEN_DEFAULTS['shadow']}", css)
            self.assertIn("--scrim:rgba(8, 9, 12, .55)", css)
            self.assertNotIn("display:none", css)
            # 非字符串值也不应注入
            p.write_text('[theme]\nradius = 123\nshadow = ["0 0 1px #000"]\n', encoding="utf-8")
            css = config.theme_css(config_path=p)
            self.assertIn("--radius:0px", css)
            self.assertIn(f"--shadow:{config.THEME_TOKEN_DEFAULTS['shadow']}", css)

    def test_theme_is_dark_by_background_luminance(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme]\nbg = "#101010"\n', encoding="utf-8")
            self.assertTrue(config.theme_is_dark(p))
            p.write_text('[theme]\nbg = "rgb(240, 240, 240)"\n', encoding="utf-8")
            self.assertFalse(config.theme_is_dark(p))
            p.write_text('[theme]\nbg = "not-a-color"\n', encoding="utf-8")
            self.assertFalse(config.theme_is_dark(p))

    def test_user_override_replaces_config_theme(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme]\npreset = "default"\nprimary = "#111111"\n', encoding="utf-8")
            ov = {"preset": "pornhub", "overrides": {"primary": "#ff6600", "bg": "#000000"}}
            css = config.theme_css(p, ov)
            self.assertIn("--bg:#000000", css)
            self.assertIn("--primary:#ff6600", css)
            self.assertIn("--card:#252525", css)
            self.assertIn("color-scheme:dark", css)
            self.assertTrue(config.theme_is_dark(p, ov))
            self.assertEqual(config.theme_preset(p, ov), "pornhub")
            self.assertEqual(config.theme_colors(p, ov)["primary"], "#ff6600")

            # 设置页选 default 覆盖 config.toml 的 pornhub（强制浅色）
            p.write_text('[theme]\npreset = "pornhub"\n', encoding="utf-8")
            ov2 = {"preset": "default", "overrides": {}}
            css2 = config.theme_css(p, ov2)
            self.assertIn("--bg:#eeeeeb", css2)
            self.assertIn("color-scheme:light", css2)
            self.assertFalse(config.theme_is_dark(p, ov2))

            # 覆盖只允许 primary/bg/card，其余键与非法值被忽略
            ov3 = {"preset": "default", "overrides": {"nav": "#ff0000", "primary": "bad; }", "bg": "#010203"}}
            css3 = config.theme_css(p, ov3)
            self.assertIn("--bg:#010203", css3)
            self.assertIn("--nav:#0a0a0a", css3)
            self.assertIn("--primary:#3273dc", css3)
            self.assertIn("color-scheme:dark", css3)
            self.assertNotIn("display:none", css3)

            # 非法/空覆盖视为无覆盖，回退跟随 config.toml
            self.assertIsNone(config.clean_theme_override({"preset": "nope", "overrides": {}}))
            self.assertIsNone(config.clean_theme_override("bad"))
            self.assertEqual(
                config.clean_theme_override({"preset": "pornhub", "overrides": {"card": "#222222"}}),
                {"preset": "pornhub", "overrides": {"card": "#222222"}})
            css4 = config.theme_css(p, {"preset": "nope"})
            self.assertIn("--bg:#1a1a1a", css4)


    def test_presets_and_labels_are_well_formed(self):
        self.assertEqual(set(config.THEME_PRESET_LABELS), set(config.THEME_PRESETS))
        known = set(config.THEME_ALL_CSS_VARS)
        for name, preset in config.THEME_PRESETS.items():
            unknown = set(preset) - known
            self.assertEqual(unknown, set(), f"preset {name} 含未知键 {unknown}")
            for key, val in preset.items():
                if key in config.THEME_DEFAULTS:
                    self.assertTrue(config._clean_color(val), f"{name}.{key}={val!r} 不是合法颜色")
                else:
                    self.assertTrue(config._clean_token(key, val), f"{name}.{key}={val!r} 不是合法 token")

    def test_resolve_theme_single_pass_and_consistency(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme]\npreset = "pornhub"\nprimary = "#111111"\n', encoding="utf-8")
            resolved = config.resolve_theme(p)
            self.assertEqual(resolved.preset, "pornhub")
            self.assertEqual(resolved.source, "config")
            self.assertTrue(resolved.is_dark)
            self.assertEqual(resolved.tokens["primary"], "#111111")
            self.assertEqual(resolved.tokens["bg"], "#1a1a1a")
            # 与各便捷函数结果一致
            self.assertEqual(config.theme_tokens(p), resolved.tokens)
            self.assertEqual(config.theme_preset(p), resolved.preset)
            self.assertEqual(config.theme_is_dark(p), resolved.is_dark)
            self.assertEqual(config.theme_css(p).count("color-scheme:dark"), 1)
            # 只有 overrides、没有合法 preset：preset 回退 default（不再与 config.toml 的 preset 打架）
            ov = {"overrides": {"primary": "#123456"}}
            resolved_ov = config.resolve_theme(p, ov)
            self.assertEqual(resolved_ov.source, "userdb")
            self.assertEqual(resolved_ov.preset, "default")
            self.assertEqual(resolved_ov.tokens["bg"], "#eeeeeb")
            self.assertEqual(resolved_ov.tokens["primary"], "#123456")
            self.assertEqual(config.theme_preset(p, ov), "default")
            self.assertIn("color-scheme:light", config.theme_css(p, ov))
            # 设置页覆盖完整替代 config.toml（含显式键）
            resolved_ov2 = config.resolve_theme(p, {"preset": "default", "overrides": {}})
            self.assertEqual(resolved_ov2.tokens["primary"], "#3273dc")

    def test_color_parsing_supports_hsl_rgb_percent_and_named(self):
        self.assertEqual(config._parse_rgb("hsl(0, 0%, 8%)"), (20, 20, 20))
        self.assertEqual(config._parse_rgb("hsl(0, 100%, 50%)"), (255, 0, 0))
        self.assertEqual(config._parse_rgb("hsla(120, 100%, 25%, .5)"), (0, 128, 0))
        self.assertEqual(config._parse_rgb("rgb(10%, 10%, 10%)"), (26, 26, 26))
        self.assertEqual(config._parse_rgb("black"), (0, 0, 0))
        self.assertIsNone(config._parse_rgb("not-a-color"))
        self.assertEqual(config.color_to_hex("#abc"), "#aabbcc")
        self.assertEqual(config.color_to_hex("rgb(255, 0, 128)"), "#ff0080")
        self.assertEqual(config.color_to_hex("hsl(0, 100%, 50%)"), "#ff0000")
        self.assertEqual(config.color_to_hex("black"), "#000000")
        self.assertIsNone(config.color_to_hex("nope"))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            for val, dark in (("hsl(0, 0%, 8%)", True), ("hsl(0, 0%, 92%)", False),
                              ("black", True), ("white", False),
                              ("rgb(10%, 10%, 10%)", True), ("#101010", True)):
                p.write_text(f'[theme]\nbg = "{val}"\n', encoding="utf-8")
                self.assertEqual(config.theme_is_dark(p), dark, val)
                expected = "color-scheme:dark" if dark else "color-scheme:light"
                self.assertIn(expected, config.theme_css(config_path=p), val)

    def test_style_css_hardcoded_colors_are_allowlisted(self):
        """style.css :root 之外的硬编码颜色只允许固定装饰/浮层色，主题相关颜色必须走 token。"""
        css = (ROOT / "avbook" / "static" / "style.css").read_text(encoding="utf-8")
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        root = re.search(r":root\s*\{.*?\}", css, re.S)
        self.assertIsNotNone(root)
        rest = css.replace(root.group(0), "", 1)
        found = set(re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|hsla?\([^)]*\)", rest))
        allowed = {
            # 封面角标 / 评分星（图片上的固定装饰色）
            "#ff4757", "#ff7a39", "#f7d774", "#d4a017", "#3b2a00", "#fb0", "#999",
            # 预览图播放角标与遮罩
            "rgba(0, 0, 0, .2)", "rgba(0, 0, 0, .55)", "rgba(33, 156, 239, 0)", "#fc8300",
            # 标签 / 提示上的半透明叠加与固定深色文字
            "rgba(10, 10, 10, .25)", "rgba(10, 10, 10, .45)", "rgba(0, 0, 0, .7)",
            # 灯箱 / 视频弹窗 / Toast（始终深色浮层）
            "rgba(8, 9, 12, .93)", "rgba(0, 0, 0, .5)", "rgba(255, 255, 255, .14)",
            "rgba(255, 255, 255, .28)", "#cfd4dc", "rgba(8, 9, 12, .92)", "#000",
            "#ffd8a8", "#9ec5fe", "rgba(20, 22, 28, .94)", "#fff",
            # 弹窗投影
            "rgba(0, 0, 0, .28)", "rgba(0, 0, 0, .3)",
        }
        self.assertEqual(found - allowed, set(),
                         "style.css 出现未登记的硬编码颜色（请改用主题 token 或加入 allowlist）")
        self.assertEqual(allowed - found, set(), "allowlist 中有已不存在的颜色，请清理")

    def test_style_css_uses_theme_tokens(self):
        """圆角/阴影/主色底文字等 token 必须真正被样式使用（防止退化成死 token）。"""
        css = (ROOT / "avbook" / "static" / "style.css").read_text(encoding="utf-8")
        for var in ("--radius", "--radius-sm", "--shadow", "--on-primary", "--pink", "--footer", "--tag-bg"):
            self.assertIn(f"var({var})", css, var)
        self.assertGreaterEqual(css.count("var(--on-primary)"), 30)
        self.assertGreaterEqual(css.count("var(--radius-sm)"), 20)
        self.assertGreaterEqual(css.count("var(--shadow)"), 5)

    def test_broken_toml_logs_warning_and_falls_back(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "config.toml"
            p.write_text('[theme\npreset = "dark"\n', encoding="utf-8")
            with self.assertLogs("avbook.config", level="WARNING") as cm:
                resolved = config.resolve_theme(p)
            self.assertEqual(resolved.preset, "default")
            self.assertEqual(resolved.source, "config")
            self.assertTrue(any("解析失败" in line for line in cm.output), cm.output)
            # 同一 mtime 内重复读取命中失败结果缓存：不会每个请求都刷日志
            config.resolve_theme(p)
            self.assertEqual(len(cm.output), 1)


class TaxonomyStaticTests(unittest.TestCase):
    def test_taxonomy_aliases_and_validate(self):
            self.assertEqual(taxonomy.validate(), [])
            # 按 type 的繁简 / 异体 / 译名归一
            self.assertEqual(taxonomy.canonical(0, "美腳"), "美脚")
            self.assertEqual(taxonomy.canonical(1, "美脚"), "美腳")
            self.assertEqual(taxonomy.canonical(0, "淋浴/沐浴"), "洗澡")
            self.assertEqual(taxonomy.canonical(0, "背後插入"), "后入")
            self.assertEqual(taxonomy.canonical(1, "パイパン"), "白虎")
            self.assertEqual(taxonomy.canonical(0, "肛交"), "肛门・肛交")
            self.assertEqual(taxonomy.canonical(0, "ぶっかけ"), "颜射")
            # 同一面板里两个不同概念不能被合并（骑乘位 vs 颜面骑乘）
            self.assertEqual(taxonomy.canonical(1, "騎乘位"), "騎乘位")
            self.assertEqual(taxonomy.canonical(1, "顏面騎乘"), "顏面騎乘")
            # 跨类型概念桥：只服务演员页芯片 / f=single
            self.assertEqual(taxonomy.concept_of(1, "偷窺"), "偷窥")
            self.assertEqual(taxonomy.concept_of(0, "偷窥"), "偷窥")
            self.assertEqual(taxonomy.concept_members("偷窥").get(1), "偷窺")
            self.assertEqual(taxonomy.concept_of(0, "单体作品"), "单体作品")
            # 原始标签 id → 本类别面板项（纠正爬虫未翻译/误译 name）
            self.assertEqual(taxonomy.panel_tag_by_value(0, "330"), "素人作品")
            self.assertEqual(taxonomy.panel_tag_by_value(0, "335"), "HDTV")
            self.assertIsNone(taxonomy.panel_tag_by_value(0, "999999"))
            self.assertEqual(taxonomy.canonical(0, "业余地面商品"), "素人作品")

class ImagesUrlTests(unittest.TestCase):
    def test_is_placeholder(self):
            self.assertTrue(images.is_placeholder(images.PLACEHOLDER_SVG, images.PLACEHOLDER_CT))
            self.assertFalse(images.is_placeholder(b"\xff\xd8\xff\xe0" + b"0" * 16, "image/jpeg"))
            # 同内容但非 SVG 类型 / 同类型但非占位内容都不算占位图
            self.assertFalse(images.is_placeholder(images.PLACEHOLDER_SVG, "image/png"))
            self.assertFalse(images.is_placeholder(b"<svg/>", images.PLACEHOLDER_CT))

    def test_validate_url(self):
            self.assertEqual(images.validate_url("https://tp.mllsh.com/a.jpg"), "https://tp.mllsh.com/a.jpg")
            self.assertEqual(
                images.validate_url("http://c0.jdbstatic.com/covers/a.jpg"),
                "https://c0.jdbstatic.com/covers/a.jpg",
            )
            self.assertIsNone(images.validate_url("https://evil.example.com/a.jpg"))
            self.assertIsNone(images.validate_url("file:///etc/passwd"))
            self.assertIsNone(images.validate_url(""))

    def test_cache_state_isolated_per_cache_dir_and_bounded(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            a = images._state_for(Path(td) / "a")
            b = images._state_for(Path(td) / "b")
            self.assertIsNot(a, b)
            self.assertIs(images._state_for(Path(td) / "a"), a)
            # 负缓存有上限：超过 _NEG_MAX 后仍保持有界
            for i in range(images._NEG_MAX + 30):
                images._neg_put(a, f"https://tp.mllsh.com/{i}.jpg")
            self.assertLessEqual(len(a.neg), images._NEG_MAX)
            self.assertEqual(len(b.neg), 0)
            # 内存命中缓存按目录隔离
            images._mem_put(a, "u1", b"data", "image/jpeg")
            self.assertIsNotNone(images._mem_get(a, "u1"))
            self.assertIsNone(images._mem_get(b, "u1"))