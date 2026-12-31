"""giscus 评论区配置（评论实体在 GitHub Discussions，本站只嵌 iframe）。

取值优先级：环境变量 `JAVDB_GISCUS_*` > `config.toml` 的 `[giscus]` > 本文件 `DEFAULTS`。
默认值指向本项目的讨论仓库（`guyueyingmu/avbookcomment`），所以**开箱即用、
评论区默认打开**；配置文件写了哪几项就覆盖哪几项，其余继续用默认值。

想关掉评论区：`[giscus] enabled = false`（或环境变量 `JAVDB_GISCUS_ENABLED=0`），
此时 settings() 返回 None，详情页不渲染评论区、不加载任何外部脚本。

term 由详情页拼：`movie:<影片 id>`，每部影片一条讨论（前缀 `movie:` 与其它项目的 `avb:`
等前缀区分开，即便共用同一个讨论仓库也不会串）。
"""
from __future__ import annotations

from pathlib import Path

from avbook import config

FIELDS = config.GISCUS_FIELDS
REQUIRED = ("repo", "repo_id", "category_id")
DEFAULT_THEME = "light"        # 浅色主题默认；深色主题自动跟随为 dark
DARK_THEME = "dark"            # [theme] 背景为深色且 [giscus] 未显式写 theme 时使用
DEFAULT_LANG = "zh-CN"
DEFAULT_MAPPING = "specific"   # 详情页 URL 不同，只有 specific 能按影片区分讨论
TERM_PREFIX = "movie"

# 内置默认：配置里没写就用这里的值（本项目的讨论仓库）
DEFAULTS = {
    "repo": "guyueyingmu/avbookcomment",
    "repo_id": "MDEwOlJlcG9zaXRvcnkzNjAxNjgyNDg=",
    "category": "General",
    "category_id": "DIC_kwDOFXe7OM4DOaz8",
}
# 这些写法视为"关闭"（TOML 的 false 经 str() 变成 "False"）
DISABLE_WORDS = {"0", "false", "no", "off", "none"}


def settings(env: "dict | None" = None, config_path: "Path | str | None" = None,
             theme_override: "dict | None" = None) -> "dict | None":
    """合并默认值与配置；显式关闭或缺必填项时返回 None。

    env 给定时只用它（测试隔离），不再读配置文件。
    theme_override 为设置页保存的主题覆盖（优先于 config.toml [theme] 决定默认深浅）。
    """
    values = dict(env) if env is not None else config.giscus_config(config_path)
    # 注意别写成 str(values.get("enabled") or "")：False or "" 会得到 ""，开关就失效了
    flag = values.get("enabled")
    if isinstance(flag, bool):
        flag = "true" if flag else "false"
    if str(flag or "").strip().lower() in DISABLE_WORDS:
        return None

    conf = {name: str(values.get(name) or "").strip() or DEFAULTS.get(name, "")
            for name in FIELDS}
    if not all(conf[name] for name in REQUIRED):
        return None
    if not conf["theme"]:
        # 未显式配置时跟随站点主题：深色主题用 dark，浅色主题用 light。
        # env 给定（测试隔离）时不读配置文件，固定用 DEFAULT_THEME。
        dark = env is None and config.theme_is_dark(config_path, theme_override)
        conf["theme"] = DARK_THEME if dark else DEFAULT_THEME
    conf["lang"] = conf["lang"] or DEFAULT_LANG
    conf["mapping"] = conf["mapping"] or DEFAULT_MAPPING
    conf["term_prefix"] = TERM_PREFIX
    return conf


def term_for(movie_id) -> str:
    """一部影片一条讨论的 giscus term。"""
    value = str(movie_id if movie_id is not None else "").strip()
    return f"{TERM_PREFIX}:{value}" if value else ""
