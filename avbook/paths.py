"""包内静态路径常量（不含可变的运行数据路径状态；运行路径统一由 config.Settings 解析）。"""
from __future__ import annotations
import os
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PKG_DIR.parent
STATIC_DIR = PKG_DIR / "static"
IS_SOURCE_CHECKOUT = (PROJECT_ROOT / "pyproject.toml").is_file()


def default_base_dir() -> Path:
    """默认数据根目录（源码检出为 <项目根>/data，pip 安装后为当前目录 ./data；不读环境变量）。"""
    return (PROJECT_ROOT if IS_SOURCE_CHECKOUT else Path.cwd()) / "data"


def env_data_dir() -> Path:
    """供 CLI 参数默认值使用的数据目录（环境变量 JAVDB_SITE_DATA 优先）。"""
    return Path(os.environ.get("JAVDB_SITE_DATA") or default_base_dir()).expanduser()


def resolve_config_path() -> Path:
    env = os.environ.get("JAVDB_SITE_CONFIG")
    if env:
        return Path(env).expanduser()
    return (PROJECT_ROOT / "config.toml") if IS_SOURCE_CHECKOUT else (Path.cwd() / "config.toml")


def env_img_cache_dir() -> Path:
    return Path(os.environ.get("JAVDB_SITE_IMG_CACHE") or (env_data_dir() / "site_cache" / "img")).expanduser()
