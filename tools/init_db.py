#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/init_db.py —— 用 avbook/schema.sql 创建空的展示库 data/javdb.db（schema v3）。

空库没有任何影片数据，但表结构完整，可直接启动站点查看界面/联调；
如需导入自有数据，请将符合 schema.sql 的数据库放到 data/javdb.db（或 --db 指定）。

用法：
  .venv\\Scripts\\python.exe tools\\init_db.py
  .venv\\Scripts\\python.exe tools\\init_db.py --dst data\\javdb.db
  .venv\\Scripts\\python.exe tools\\init_db.py --force   # 覆盖已有库文件（会删除旧库！）
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_SQL = ROOT / "avbook" / "schema.sql"
DEFAULT_DST = ROOT / "data" / "javdb.db"


def init_empty_db(dst: Path, force: bool = False) -> int:
    if not SCHEMA_SQL.is_file():
        print(f"找不到 schema.sql：{SCHEMA_SQL}", file=sys.stderr)
        return 2
    if dst.exists():
        if not force:
            print(f"目标已存在：{dst}\n"
                  f"如需重建为空库请加 --force（注意：会删除现有数据库文件！）", file=sys.stderr)
            return 2
        dst.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(dst))
    try:
        con.executescript(SCHEMA_SQL.read_text(encoding="utf-8"))
        now = str(int(time.time()))
        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '1')")
        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('source', 'empty')")
        con.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('built_at', ?)", (now,))
        con.commit()
    finally:
        con.close()
    print(f"已创建空展示库：{dst}")
    print("提示：空库没有影片数据；可启动站点查看界面，但列表为空。")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="创建空的 AvBook 展示库（avbook/schema.sql，schema v3）")
    ap.add_argument("--dst", default=str(DEFAULT_DST), help=f"目标库路径（默认 {DEFAULT_DST}）")
    ap.add_argument("--force", action="store_true", help="目标已存在时覆盖（会删除现有数据库文件）")
    args = ap.parse_args(argv)
    return init_empty_db(Path(args.dst).resolve(), force=args.force)


if __name__ == "__main__":
    raise SystemExit(main())
