"""站点主题用例：读取/保存/清除设置页主题覆盖，组装当前生效主题信息。

优先级：站点设置（用户库 site_settings.theme）> config.toml [theme] > 默认值。
"""
from __future__ import annotations

import logging
import sqlite3

from avbook import config
from avbook.app import AppContext

logger = logging.getLogger(__name__)


def safe_theme_override(users) -> "dict | None":
    """读取设置页主题覆盖；用户库异常/未初始化时返回 None（回退 config.toml）。"""
    try:
        return users.get_theme_override()
    except sqlite3.Error as exc:
        logger.warning("主题设置读取失败，回退 config.toml: %s", exc)
        return None


def theme_payload(app: AppContext) -> dict:
    """当前主题状态：生效 preset、用户覆盖的颜色、当前生效值（含取色器用 hex）、来源与可用预设。"""
    cfg = app.settings.config_path
    override = safe_theme_override(app.users)
    resolved = config.resolve_theme(cfg, override)
    tokens = resolved.tokens
    applied = override if resolved.source == "userdb" else None
    return {
        "preset": resolved.preset,
        "overrides": dict(applied["overrides"]) if applied else {},
        "effective": {key: tokens[key] for key in config.THEME_OVERRIDE_KEYS},
        "effective_hex": {key: config.color_to_hex(tokens[key]) or ""
                          for key in config.THEME_OVERRIDE_KEYS},
        "source": resolved.source,
        "config_preset": config.theme_preset(cfg),
        "presets": [{"id": pid, "label": config.THEME_PRESET_LABELS.get(pid, pid)}
                    for pid in config.THEME_PRESETS],
    }


def theme_get(app: AppContext, body: dict, args: dict) -> dict:
    return theme_payload(app)


def theme_save(app: AppContext, body: dict, args: dict) -> dict:
    overrides = body.get("overrides")
    app.users.save_theme_override(body.get("preset"), overrides if isinstance(overrides, dict) else {})
    return theme_payload(app)


def theme_reset(app: AppContext, body: dict, args: dict) -> dict:
    app.users.clear_theme_override()
    return theme_payload(app)
