#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/build_site_db.py —— 展示站只读库构建 CLI（薄封装，核心实现位于 avbook/etl/）。

用法：
  .venv\\Scripts\\python.exe tools\\build_site_db.py
  .venv\\Scripts\\python.exe tools\\build_site_db.py --src path\\to\\crawler\\javdb.db --dst data\\javdb.db
  .venv\\Scripts\\python.exe tools\\build_site_db.py --from-parsed                 # 只跑物化（改 taxonomy 后快）
  .venv\\Scripts\\python.exe tools\\build_site_db.py --parse-only                  # 只解析源库，更新 javdb_parsed.db
  .venv\\Scripts\\python.exe tools\\build_site_db.py --incremental                 # 基于现有目标库增量更新
  .venv\\Scripts\\python.exe tools\\build_site_db.py --no-user-db                  # 构建时不校验用户库覆盖

标签覆盖（阶段 3 起）：主库 movie_tags 只保存原始标签基座，绝不写入用户覆盖。
用户库 movie_tag_overrides 由运行期 TagOverrideSnapshot 内存叠加（--user-db 仅用于构建时校验
覆盖可解析性并统计条数）。表结构与索引唯一事实来源为 avbook/schema.sql。

注意：Windows 下若展示站服务正在运行并打开了目标库，原子替换会失败；
请先停止展示站服务，或先用 --dst 输出到新文件验证后再手动替换。
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from avbook.etl.ddl import DEFAULT_DST, DEFAULT_SRC
from avbook.etl.pipeline import build_site_db


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="从爬虫主库原始 JSON 构建展示站只读库（schema v3，两阶段 + 增量）")
    ap.add_argument("--src",
                    default=os.environ.get("JAVDB_CRAWLER_DB") or str(DEFAULT_SRC),
                    help=f"源 javdb.db（默认 {DEFAULT_SRC}）")
    ap.add_argument("--dst",
                    default=os.environ.get("JAVDB_SITE_DB") or str(DEFAULT_DST),
                    help=f"目标 javdb.db（默认 {DEFAULT_DST}）")
    ap.add_argument("--parsed-db", default="",
                    help="解析产物路径（默认目标库同目录 javdb_parsed.db，旁路库为 <parsed>.tags）")
    ap.add_argument("--from-parsed", action="store_true",
                    help="只跑物化阶段：用已有 parsed 产物 + taxonomy 重新生成标签表（改 taxonomy 后快）")
    ap.add_argument("--parse-only", action="store_true",
                    help="只跑解析阶段：更新 parsed 产物，不动目标展示库")
    ap.add_argument("--incremental", action="store_true",
                    help="增量构建：基于现有目标库只重解析变化影片（要求 taxonomy 未变化）")
    ap.add_argument("--keep-raw", default="",
                    help="可选：同时把原始 detail_z/list_json/magnets.raw_z 复制到指定 raw 库")
    ap.add_argument("--user-db", default="",
                    help="用户状态库（仅校验覆盖可解析性，不写入 movie_tags；默认取 JAVDB_SITE_USER_DB 或目标库同目录 javdb_user.db）")
    ap.add_argument("--no-user-db", action="store_true",
                    help="不读取用户库校验标签覆盖（纯原始基座构建）")
    ap.add_argument("--vacuum", action="store_true",
                    help="构建后执行 VACUUM（默认跳过：新库无删除，VACUUM 耗时且收益很小）")
    ap.add_argument("--no-ltx-tag", action="store_true",
                    help="重建后不自动给 /ltx 命中的影片补「LTX破解」基座标签")
    args = ap.parse_args(argv)
    modes = sum(bool(x) for x in (args.from_parsed, args.parse_only, args.incremental))
    if modes > 1:
        ap.error("--from-parsed / --parse-only / --incremental 只能选一个")
    if args.no_user_db:
        user_db = ""
    elif args.user_db:
        user_db = Path(args.user_db)
    else:
        user_db = None
    build_site_db(Path(args.src), Path(args.dst),
                  keep_raw=Path(args.keep_raw) if args.keep_raw else None,
                  user_db=user_db, vacuum=args.vacuum,
                  parsed_db=Path(args.parsed_db) if args.parsed_db else None,
                  from_parsed=args.from_parsed,
                  parse_only=args.parse_only,
                  incremental=args.incremental,
                  ltx_tag=not args.no_ltx_tag)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
