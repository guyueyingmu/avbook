"""站点配置与主题：Settings（不可变路径与站点设置）+ config.toml 读取与主题生成。

优先级：显式参数（CLI）> 环境变量 > 默认值。
config.toml 的 [site] target_base 与 [theme] 修改后按文件 mtime 缓存自动刷新（刷新页面即生效）。
"""
from __future__ import annotations
import colorsys
import logging
import os
import re
import threading
import tomllib
from dataclasses import dataclass
from pathlib import Path
from avbook import paths, constants as app_constants

logger = logging.getLogger(__name__)

DEFAULT_TARGET_BASE = app_constants.TARGET_BASE_DEFAULT
THEME_DEFAULTS = {
    "bg": "#eeeeeb",
    "card": "#ffffff",
    "text": "#4a4a4a",
    "text_strong": "#363636",
    "muted": "#7a7a7a",
    "line": "#dbdbdb",
    "line_soft": "#ededed",
    "primary": "#3273dc",
    "primary_dark": "#1c64c9",
    "info": "#3e8ed0",
    "info_dark": "#3488ce",
    "nav": "#0a0a0a",
    "nav_text": "#ffffff",
    "footer": "#363636",
    "green": "#48c78e",
    "danger": "#f14668",
    "danger_dark": "#cc0f35",
    "warning": "#ffe08a",
    "link": "#485fc7",
    "pink": "#e64980",
    "orange": "#f08c00",
    "red": "#e03131",
    "card_2": "#f5f5f5",
    "tag_bg": "#e2e2e2",
    "on_primary": "#ffffff",
    "hover": "#363636",
}

# 配置键 → CSS 变量名（与 static/style.css :root 中的默认值一一对应）
THEME_CSS_VARS = {
    "bg": "--bg",
    "card": "--card",
    "text": "--text",
    "text_strong": "--text-strong",
    "muted": "--muted",
    "line": "--line",
    "line_soft": "--line-soft",
    "primary": "--primary",
    "primary_dark": "--primary-dark",
    "info": "--info",
    "info_dark": "--info-dark",
    "nav": "--nav",
    "nav_text": "--nav-text",
    "footer": "--footer",
    "green": "--green",
    "danger": "--danger",
    "danger_dark": "--danger-dark",
    "warning": "--warning",
    "link": "--link",
    "pink": "--pink",
    "orange": "--orange",
    "red": "--red",
    "card_2": "--card-2",
    "tag_bg": "--tag-bg",
    "on_primary": "--on-primary",
    "hover": "--hover",
}

# 非颜色 token（圆角/阴影/遮罩）默认值，同样可由 [theme] 显式覆盖
THEME_TOKEN_DEFAULTS = {
    "radius": "0px",
    "shadow": "none",
    "scrim": "rgba(8, 9, 12, .55)",
}
THEME_TOKEN_CSS_VARS = {
    "radius": "--radius",
    "shadow": "--shadow",
    "scrim": "--scrim",
}
THEME_ALL_CSS_VARS = {**THEME_CSS_VARS, **THEME_TOKEN_CSS_VARS}

# 主题预设：preset 打底，[theme] 里显式写的键再覆盖。
# 删除 preset（或写 "default"）即一键回退默认浅色主题。
_DARK_PRESET = {
    "bg": "#1a1a1a",
    "card": "#252525",
    "card_2": "#2e2e2e",
    "tag_bg": "#242424",
    "text": "#b8b8b8",
    "text_strong": "#f0f0f0",
    "muted": "#8a8a8a",
    "line": "#3a3a3a",
    "line_soft": "#2c2c2c",
    "primary": "#3e8ed0",
    "primary_dark": "#3273dc",
    "on_primary": "#ffffff",
    "hover": "#ffffff",
    "info": "#3e8ed0",
    "info_dark": "#3273dc",
    "nav": "#121212",
    "nav_text": "#e6e6e6",
    "footer": "#1c1c1c",
    "green": "#48c78e",
    "danger": "#f14668",
    "danger_dark": "#e63950",
    "warning": "#ffe08a",
    "link": "#5aa9e6",
    "pink": "#f06595",
    "orange": "#ffa94d",
    "red": "#ff6b6b",
    "radius": "6px",
    "shadow": "0 1px 3px rgba(0, 0, 0, .4)",
    "scrim": "rgba(0, 0, 0, .65)",
}
# Pornhub 强调色：把蓝色系换成 Pornhub 橙（橙底黑字 + 浅橙 hover）；深/浅两套预设共用
_PORNHUB_ACCENTS = {
    "primary": "#ff9000",
    "primary_dark": "#e07d00",
    "info": "#ff9000",
    "info_dark": "#e07d00",
    "link": "#ff9000",
    "on_primary": "#000000",
    "hover": "#ffb347",
}
THEME_PRESETS = {
    "default": {},
    "dark": _DARK_PRESET,
    # pornhub 以 dark（JavDB 深色）为底，仅把蓝色系换成 Pornhub 橙色
    "pornhub": {**_DARK_PRESET, **_PORNHUB_ACCENTS},
    # pornhub_light 以 default（JavDB 浅色）为底，仅把蓝色系换成 Pornhub 橙色（橙底黑字 + 浅橙 hover）
    "pornhub_light": dict(_PORNHUB_ACCENTS),
}
DEFAULT_THEME_PRESET = "default"
# 预设展示名（设置页 / API 共用）
THEME_PRESET_LABELS = {
    "default": "默认浅色",
    "dark": "JavDB 深色",
    "pornhub": "Pornhub 深色",
    "pornhub_light": "Pornhub 浅色",
}
# 设置页允许自定义的 3 个常用颜色（其余颜色跟随预设）
THEME_OVERRIDE_KEYS = ("primary", "bg", "card")

_COLOR_RE = re.compile(
    r"^(?:#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})"
    r"|(?:rgb|rgba|hsl|hsla)\([0-9a-zA-Z.%\s,/+-]{1,60}\)"
    r"|[a-zA-Z]{3,24})$"
)

_FILE_CACHE_LOCK = threading.Lock()
_FILE_CACHE: dict = {}


def _load_file(config_path: "Path | str | None" = None) -> dict:
    p = Path(config_path).expanduser() if config_path else paths.resolve_config_path()
    try:
        mtime = p.stat().st_mtime_ns
        key = str(p.resolve())
    except OSError:
        return {}
    with _FILE_CACHE_LOCK:
        hit = _FILE_CACHE.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
    try:
        with p.open("rb") as fh:
            data = tomllib.load(fh)
        result = data if isinstance(data, dict) else {}
    except OSError:
        return {}
    except tomllib.TOMLDecodeError as exc:
        # 语法错误仍按空配置回退（保持既有行为），但必须留痕；失败结果同样按 mtime 缓存，
        # 避免每个请求都重复读文件并刷日志（文件改动后 mtime 变化才会再次告警）。
        logger.warning("配置文件解析失败，已回退默认配置 %s: %s", p, exc)
        result = {}
    with _FILE_CACHE_LOCK:
        if len(_FILE_CACHE) > 32:
            _FILE_CACHE.clear()
        _FILE_CACHE[key] = (mtime, result)
    return result


def get_target_base(config_path: "Path | str | None" = None) -> str:
    """动态读取目标站域名：环境变量 JAVDB_SITE_TARGET_BASE 优先，其次 config.toml [site]，刷新即生效。"""
    env = (os.environ.get("JAVDB_SITE_TARGET_BASE") or "").strip()
    if env:
        return env.rstrip("/")
    site = _load_file(config_path).get("site") or {}
    val = str(site.get("target_base") or site.get("target_domain") or "").strip()
    return (val or DEFAULT_TARGET_BASE).rstrip("/")


# 评论区字段（与 avbook/giscus.py 的 settings() 返回键一一对应；enabled 不在此列，单独取）
GISCUS_FIELDS = ("repo", "repo_id", "category", "category_id", "theme", "lang", "mapping")
ENV_GISCUS_PREFIX = "JAVDB_GISCUS_"


def giscus_config(config_path: "Path | str | None" = None) -> dict:
    """评论区（giscus）配置：环境变量 JAVDB_GISCUS_* > config.toml [giscus] > 空串。

    七个字段都可选，缺省留空串；空串由 giscus.settings() 用内置默认值补上。
    关掉评论区：`[giscus] enabled = false`，或环境变量 JAVDB_GISCUS_ENABLED=0。
    环境变量名是字段名大写加前缀，例如 JAVDB_GISCUS_REPO_ID。
    """
    section = _load_file(config_path).get("giscus")
    section = section if isinstance(section, dict) else {}
    out: dict[str, str] = {}
    for field in GISCUS_FIELDS:
        raw = (os.environ.get(ENV_GISCUS_PREFIX + field.upper()) or "").strip()
        if not raw:
            raw = str(section.get(field) or "").strip()
        out[field] = raw
    # TOML 里 enabled 可能写成 true/false，统一转成小写字符串交给 giscus.py 判断。
    # 不能写 str(section.get("enabled") or "")：False or "" 得到 ""，false 会被当成没写。
    raw_enabled = section.get("enabled", "")
    if isinstance(raw_enabled, bool):
        raw_enabled = "true" if raw_enabled else "false"
    out["enabled"] = ((os.environ.get(ENV_GISCUS_PREFIX + "ENABLED") or "").strip()
                      or str(raw_enabled).strip())
    return out


@dataclass(frozen=True)
class Settings:
    """不可变的站点运行配置（路径集中解析，不在运行时改写模块全局变量）。"""

    db_path: Path
    user_db_path: Path
    img_cache_dir: Path
    data_dir: Path
    config_path: Path
    per_page: int = app_constants.DEFAULT_PER_PAGE
    target_base: str = ""

    @classmethod
    def resolve(cls, data_dir=None, db_path=None, user_db_path=None, img_cache_dir=None,
                config_path=None, per_page: "int | None" = None,
                environ: "dict | None" = None) -> "Settings":
        env = os.environ if environ is None else environ
        dd = data_dir or env.get("JAVDB_SITE_DATA") or paths.default_base_dir()
        dd_p = Path(dd).expanduser().resolve()
        db_p = Path(db_path or env.get("JAVDB_SITE_DB") or (dd_p / "javdb.db")).expanduser().resolve()
        udb_p = Path(user_db_path or env.get("JAVDB_SITE_USER_DB")
                     or (dd_p / "javdb_user.db")).expanduser().resolve()
        img_p = Path(img_cache_dir or env.get("JAVDB_SITE_IMG_CACHE")
                     or (dd_p / "site_cache" / "img")).expanduser().resolve()
        cfg_p = Path(config_path or env.get("JAVDB_SITE_CONFIG")
                     or paths.resolve_config_path()).expanduser().resolve()
        pp = int(per_page or app_constants.DEFAULT_PER_PAGE)
        tb = get_target_base(cfg_p)
        return cls(
            db_path=db_p, user_db_path=udb_p, img_cache_dir=img_p, data_dir=dd_p,
            config_path=cfg_p, per_page=pp, target_base=tb,
        )

    @classmethod
    def default(cls) -> "Settings":
        return cls.resolve()

    @classmethod
    def from_dirs(cls, data_dir=None, db_path=None, user_db_path=None, img_cache_dir=None) -> "Settings":
        return cls.resolve(data_dir=data_dir, db_path=db_path, user_db_path=user_db_path,
                           img_cache_dir=img_cache_dir)

    def effective_target_base(self) -> str:
        """读取当前生效的目标站域名（跟随 config.toml 修改刷新）。"""
        return get_target_base(self.config_path)


def _clean_color(value) -> str:
    """校验单个颜色值，防止向 CSS 注入任意内容；非法返回空串。"""
    if not isinstance(value, str):
        return ""
    val = value.strip()
    if not val or len(val) > 80 or not _COLOR_RE.match(val):
        return ""
    return val


_RADIUS_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3})?(?:px|rem|em|%)$")
_SHADOW_RE = re.compile(r"^[0-9a-zA-Z#%.,()\s-]{1,120}$")


def _clean_token(key: str, value) -> str:
    """校验非颜色主题 token（圆角/阴影/遮罩），非法返回空串。"""
    if key == "radius":
        if isinstance(value, str):
            val = value.strip()
            if _RADIUS_RE.match(val):
                return val
        return ""
    if key == "shadow":
        if isinstance(value, str):
            val = " ".join(value.split())
            low = val.lower()
            if val and _SHADOW_RE.match(val) and "url(" not in low and "expression(" not in low:
                return val
        return ""
    # scrim 是颜色值
    return _clean_color(value)


def clean_theme_override(override) -> "dict | None":
    """校验设置页保存的主题覆盖 {preset, overrides}；非法/为空返回 None。

    overrides 只接受 THEME_OVERRIDE_KEYS（primary/bg/card）三个颜色键，非法颜色忽略。
    """
    if not isinstance(override, dict):
        return None
    preset = str(override.get("preset") or "").strip().lower()
    if preset not in THEME_PRESETS:
        preset = ""
    raw = override.get("overrides")
    overrides: dict[str, str] = {}
    if isinstance(raw, dict):
        for key in THEME_OVERRIDE_KEYS:
            val = _clean_color(raw.get(key))
            if val:
                overrides[key] = val
    if not preset and not overrides:
        return None
    return {"preset": preset or DEFAULT_THEME_PRESET, "overrides": overrides}


@dataclass(frozen=True)
class ResolvedTheme:
    """一次解析后的主题状态（tokens 为默认值 + 预设 + 显式键/覆盖的完整合并结果）。"""

    preset: str
    tokens: dict
    is_dark: bool
    source: str  # "userdb"（设置页覆盖）| "config"（config.toml / 默认值）


def resolve_theme(config_path: "Path | str | None" = None,
                  override: "dict | None" = None) -> ResolvedTheme:
    """一次解析当前生效主题：preset、全部 token、深浅与来源。

    优先级：设置页覆盖（override，存在时完整替代 config.toml 的 [theme]）> config.toml [theme] > 默认值。
    每项都做白名单校验，非法值忽略并回退。
    """
    clean = clean_theme_override(override)
    tokens = {**THEME_DEFAULTS, **THEME_TOKEN_DEFAULTS}
    if clean is not None:
        tokens.update(THEME_PRESETS[clean["preset"]])
        tokens.update(clean["overrides"])
        return ResolvedTheme(clean["preset"], tokens, _is_dark_color(tokens["bg"]), "userdb")
    theme = _load_file(config_path).get("theme")
    theme = theme if isinstance(theme, dict) else {}
    name = str(theme.get("preset") or "").strip().lower()
    preset = name if name in THEME_PRESETS else DEFAULT_THEME_PRESET
    tokens.update(THEME_PRESETS[preset])
    for key in THEME_DEFAULTS:
        val = _clean_color(theme.get(key))
        if val:
            tokens[key] = val
    for key in THEME_TOKEN_DEFAULTS:
        val = _clean_token(key, theme.get(key))
        if val:
            tokens[key] = val
    return ResolvedTheme(preset, tokens, _is_dark_color(tokens["bg"]), "config")


def theme_preset(config_path: "Path | str | None" = None,
                 override: "dict | None" = None) -> str:
    """当前 preset：设置页覆盖（override）优先于 config.toml [theme]，非法回退 default。"""
    return resolve_theme(config_path, override).preset


def theme_tokens(config_path: "Path | str | None" = None,
                 override: "dict | None" = None) -> dict:
    """合并后的完整主题 token（预设打底，config.toml 显式键 / 设置页覆盖再叠加）。"""
    return dict(resolve_theme(config_path, override).tokens)


def theme_colors(config_path: "Path | str | None" = None,
                 override: "dict | None" = None) -> dict:
    """当前主题的全部颜色键（不含圆角/阴影/遮罩 token）。"""
    tokens = resolve_theme(config_path, override).tokens
    return {key: tokens[key] for key in THEME_DEFAULTS}


def theme_css(config_path: "Path | str | None" = None,
              override: "dict | None" = None) -> str:
    """生成主题覆盖样式（输出 THEME_ALL_CSS_VARS 声明的全部 token；只解析一次主题）。

    深色主题同时输出 color-scheme:dark，让原生控件（checkbox/滚动条/下拉）跟着变深。
    """
    resolved = resolve_theme(config_path, override)
    decls = [f"{THEME_ALL_CSS_VARS[k]}:{v}" for k, v in resolved.tokens.items()]
    decls.append("color-scheme:dark" if resolved.is_dark else "color-scheme:light")
    return ":root{" + ";".join(decls) + "}"


# 常见 CSS 颜色名（供 _parse_rgb 使用；未收录的颜色名按无法解析处理）
_NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255), "gray": (128, 128, 128), "grey": (128, 128, 128),
    "silver": (192, 192, 192), "red": (255, 0, 0), "maroon": (128, 0, 0), "yellow": (255, 255, 0),
    "olive": (128, 128, 0), "lime": (0, 255, 0), "green": (0, 128, 0), "aqua": (0, 255, 255),
    "cyan": (0, 255, 255), "teal": (0, 128, 128), "blue": (0, 0, 255), "navy": (0, 0, 128),
    "fuchsia": (255, 0, 255), "magenta": (255, 0, 255), "purple": (128, 0, 128),
    "orange": (255, 165, 0), "pink": (255, 192, 203), "brown": (165, 42, 42), "gold": (255, 215, 0),
    "beige": (245, 245, 220), "ivory": (255, 255, 240), "whitesmoke": (245, 245, 245),
    "gainsboro": (220, 220, 220), "lightgray": (211, 211, 211), "lightgrey": (211, 211, 211),
    "darkgray": (169, 169, 169), "darkgrey": (169, 169, 169), "dimgray": (105, 105, 105),
    "dimgrey": (105, 105, 105),
}


def _rgb_channel(token: str) -> "int | None":
    """解析 rgb() 单个通道：0-255 数值或 0%-100% 百分比；非法返回 None。"""
    try:
        num = float(token[:-1]) * 2.55 if token.endswith("%") else float(token)
    except ValueError:
        return None
    return min(255, max(0, int(round(num))))


def _parse_rgb(value) -> "tuple[int, int, int] | None":
    """解析 #hex、rgb()/rgba()、hsl()/hsla() 或常见颜色名为 (r, g, b)；无法解析返回 None。"""
    if not isinstance(value, str):
        return None
    val = value.strip().lower()
    if val.startswith("#"):
        h = val[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h[:3])
        elif len(h) in (6, 8):
            h = h[:6]
        else:
            return None
        try:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            return None
    m = re.match(r"^rgba?\(([^)]*)\)$", val)
    if m:
        parts = [x for x in re.split(r"[,\s/]+", m.group(1).strip()) if x]
        if len(parts) < 3:
            return None
        rr, gg, bb = (_rgb_channel(parts[0]), _rgb_channel(parts[1]), _rgb_channel(parts[2]))
        if rr is None or gg is None or bb is None:
            return None
        return rr, gg, bb
    m = re.match(r"^hsla?\(([^)]*)\)$", val)
    if m:
        parts = [x for x in re.split(r"[,\s/]+", m.group(1).strip()) if x]
        if len(parts) < 3 or not parts[1].endswith("%") or not parts[2].endswith("%"):
            return None
        try:
            hue = float(parts[0].removesuffix("deg")) % 360
            sat = min(100.0, max(0.0, float(parts[1][:-1]))) / 100
            light = min(100.0, max(0.0, float(parts[2][:-1]))) / 100
        except ValueError:
            return None
        r, g, b = colorsys.hls_to_rgb(hue / 360, light, sat)
        return int(round(r * 255)), int(round(g * 255)), int(round(b * 255))
    return _NAMED_COLORS.get(val)


def color_to_hex(value) -> "str | None":
    """把任意受支持的颜色格式规范成 #rrggbb；无法解析返回 None。"""
    rgb = _parse_rgb(value)
    if rgb is None:
        return None
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def _is_dark_color(value) -> bool:
    """按亮度（0.299R + 0.587G + 0.114B < 128）判断是否为深色；无法解析按浅色处理。"""
    rgb = _parse_rgb(value)
    if rgb is None:
        return False
    r, g, b = rgb
    return (0.299 * r + 0.587 * g + 0.114 * b) < 128


def theme_is_dark(config_path: "Path | str | None" = None,
                  override: "dict | None" = None) -> bool:
    """当前主题背景是否为深色（供 color-scheme 与 giscus 评论区默认主题跟随）。"""
    return resolve_theme(config_path, override).is_dark


TARGET_BASE = DEFAULT_TARGET_BASE
