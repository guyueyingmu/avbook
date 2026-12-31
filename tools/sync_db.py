#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/sync_db.py —— 把爬虫项目的主库同步到展示站 data/javdb.db。

默认走新 schema 构建（tools/build_site_db.py）：只读打开爬虫主库，解析原始
detail_z/magnets.raw_z 与 web_ed2k，生成面向展示查询的新 schema 只读库（schema v2）
（主库保留纯净标签基座，用户覆盖运行期叠加）后原子替换。
`--mode full` 保留原行为：用 SQLite backup API 全量备份主库（仅作原始备份，不用于展示）。

用法：
  .venv\\Scripts\\python.exe tools\\sync_db.py
  .venv\\Scripts\\python.exe tools\\sync_db.py --src path\\to\\crawler\\javdb.db
  .venv\\Scripts\\python.exe tools\\sync_db.py --mode full
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 源库为配套爬虫项目的主库；默认占位路径，可用 --src 或 JAVDB_CRAWLER_DB 指定
DEFAULT_SRC = ROOT / "data" / "javdb_crawler.db"
DEFAULT_DST = ROOT / "data" / "javdb.db"


def _full_backup(src: Path, dst: Path) -> None:
    """原逻辑：SQLite backup API 全量复制（对 WAL 安全，可在线执行）。"""
    if not src.exists():
        raise SystemExit(f"找不到源数据库：{src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".syncing")
    if tmp.exists():
        tmp.unlink()
    t0 = time.time()
    s = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=60)
    d = sqlite3.connect(str(tmp), timeout=60)
    try:
        s.backup(d, pages=-1, sleep=0.05)
    finally:
        d.close()
        s.close()
    try:
        os.replace(tmp, dst)
    except PermissionError as exc:
        raise SystemExit(
            f"全量备份已生成在 {tmp}，但无法替换 {dst}（可能展示站服务正在占用）：{exc}\n"
            f"请停止展示站服务后重试，或手动替换。")
    print(f"已全量同步主库：{src} -> {dst}（{dst.stat().st_size / 1048576:.1f} MB，"
          f"{time.time() - t0:.1f}s）")


def sync(src: Path, dst: Path, *, mode: str = "slim", user_db=None) -> None:
    if mode == "full":
        _full_backup(src, dst)
        return
    ROOT_STR = str(Path(__file__).resolve().parent.parent)
    if ROOT_STR not in sys.path:
        sys.path.insert(0, ROOT_STR)
    from avbook.etl import pipeline
    pipeline.build_site_db(src, dst, user_db=user_db)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="同步爬虫主库到展示站 data/javdb.db")
    ap.add_argument("--src", default=os.environ.get("JAVDB_CRAWLER_DB") or str(DEFAULT_SRC),
                    help=f"源 javdb.db（默认 {DEFAULT_SRC}）")
    ap.add_argument("--dst", default="",
                    help="目标库（slim 默认 data/javdb.db；full 默认 data/javdb_full.db）")
    ap.add_argument("--mode", choices=("slim", "full"), default="slim",
                    help="slim=构建新 schema 展示库（默认）；full=SQLite backup 全量备份原始库")
    ap.add_argument("--user-db", default="",
                    help="用户状态库（仅校验覆盖可解析性，不写入 movie_tags）")
    ap.add_argument("--no-user-db", action="store_true", help="不读取用户库校验覆盖（纯原始基座构建）")
    args = ap.parse_args(argv)
    default_dst = ROOT / "data" / ("javdb_full.db" if args.mode == "full" else "javdb.db")
    dst = Path(args.dst or os.environ.get("JAVDB_SITE_DB") or default_dst)
    if args.no_user_db:
        user_db = ""
    elif args.user_db:
        user_db = Path(args.user_db)
    else:
        user_db = None
    sync(Path(args.src).expanduser().resolve(), dst.expanduser().resolve(),
         mode=args.mode, user_db=user_db)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
