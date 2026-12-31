"""LTX 标签批量补标逻辑（供 ETL pipeline 与 tools/add_ltx_tag.py CLI 共用）。

这是构建期/维护期的显式基座补标工具（直接写 movie_tags），区别于用户标签覆盖。
复用 CatalogRepo 实例在自己的目标库上查询候选与词表，绝不改写运行期全局路径或关闭其他连接。
"""
from __future__ import annotations
import logging
import re
import sqlite3
import time
from pathlib import Path
from avbook import taxonomy
from avbook.constants import LTX_MAGNET_KEYWORD, LTX_MAGNET_SINCE, LTX_TAG_NAME, TYPE_NAMES
from avbook.db.repo import CatalogRepo
from avbook.userdb import UserStore

logger = logging.getLogger(__name__)


def parse_since(value) -> str:
    """严格校验 since（YYYY-MM-DD）；留空用默认 LTX_MAGNET_SINCE，非法直接报错。"""
    s = str(value or "").strip()
    if not s:
        return LTX_MAGNET_SINCE
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise ValueError(f"--since 需为 YYYY-MM-DD：{s}")
    try:
        time.strptime(s, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"--since 日期非法：{s}") from exc
    return s


def apply_ltx_tag(db_path, *, since=None, apply: bool = False,
                  limit: int = 0, quiet: bool = False) -> dict:
    """给满足 /ltx 条件的影片直接在目标主库添加「LTX破解」标签（维护/构建期专用）。"""
    db_path = Path(db_path).expanduser().resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"找不到主库：{db_path}")
    since_s = parse_since(since)

    # 为保持与 /ltx 候选页一致，若目标库旁存在用户库则只读参考其覆盖快照（不修改用户库）
    udb_path = db_path.parent / "javdb_user.db"
    users = None
    if udb_path.is_file():
        users = UserStore(udb_path)
        users.ensure_schema()

    repo = CatalogRepo(db_path, user_store=users)
    try:
        with repo.session():
            candidates = repo.ltx_candidate_ids(since_s)
            if limit and limit > 0:
                candidates = candidates[:limit]

            stats: dict = {
                "since": since_s, "db": str(db_path), "apply": bool(apply),
                "candidates": len(candidates), "already": 0, "planned": 0, "added": 0,
                "by_type": {}, "new_tags": [],
            }
            id_to_name = repo.catalog().tag_id_to_name()
            base_cache: dict[str, set[str]] = {}
            plans: list = []
            for mid, mtype in candidates:
                canon = taxonomy.canonical(mtype, LTX_TAG_NAME) or LTX_TAG_NAME
                target = repo.catalog().resolve_tag_id(mtype, canon) or taxonomy.tag_id(mtype, canon)
                if mid not in base_cache:
                    base_cache[mid] = {r["tag_id"] for r in repo.get_base_tag_rows(mid)}
                if target in base_cache[mid]:
                    stats["already"] += 1
                    continue
                plans.append((mid, target))
                stats["by_type"][mtype] = stats["by_type"].get(mtype, 0) + 1
                if target not in id_to_name and target not in stats["new_tags"]:
                    stats["new_tags"].append(target)
            stats["planned"] = len(plans)
    finally:
        if users is not None:
            users.close()

    if apply and plans:
        con = sqlite3.connect(str(db_path), timeout=10, isolation_level=None)
        try:
            con.execute("PRAGMA busy_timeout=8000")
            con.execute("BEGIN IMMEDIATE")
            try:
                for mid, target in plans:
                    cur = con.execute(
                        "INSERT OR IGNORE INTO movie_tags (movie_id, tag_id) VALUES (?, ?)",
                        (mid, target))
                    if cur.rowcount and cur.rowcount > 0:
                        stats["added"] += 1
                for target in sorted({p[1] for p in plans}):
                    row = con.execute("SELECT 1 FROM tags WHERE tag_id=?", (target,)).fetchone()
                    if row is None:
                        parsed = taxonomy.parse_tag_id(target)
                        if parsed is None:
                            continue
                        t_int, nm = parsed
                        nm = taxonomy.panel_tag_by_value(t_int, nm) or nm
                        con.execute(
                            "INSERT INTO tags (tag_id, type, name, movie_count) VALUES (?, ?, ?, 0)",
                            (target, t_int, nm))
                    con.execute(
                        "UPDATE tags SET movie_count = "
                        "(SELECT COUNT(*) FROM movie_tags WHERE tag_id = ?) WHERE tag_id = ?",
                        (target, target))
                con.execute("COMMIT")
            except Exception:
                con.execute("ROLLBACK")
                raise
        finally:
            con.close()
        stats["tag_counts"] = {}
        ro = CatalogRepo(db_path)
        try:
            with ro.session():
                ro_cat = ro.catalog()
                for target in sorted({p[1] for p in plans}):
                    stats["tag_counts"][target] = ro_cat.tag_count(target)
        finally:
            pass

    if not quiet:
        _print_report(stats)
    return stats


add_ltx_tag = apply_ltx_tag


def _print_report(stats: dict) -> None:
    mode = "写入" if stats["apply"] else "预览（未写入任何数据，加 --apply 才写入）"
    print(f"[{mode}]")
    print(f"  主库     : {stats['db']}")
    print(f"  筛选条件 : magnets.created_at > {stats['since']} 且 magnets.name 含 "
          f"\"{LTX_MAGNET_KEYWORD}\"，且标签不含「{LTX_TAG_NAME}」")
    print(f"  命中候选 : {stats['candidates']} 部")
    print(f"  已含标签 : {stats['already']} 部（跳过）")
    parts = [f"{TYPE_NAMES.get(t_int, f'type{t_int}')} {stats['by_type'][t_int]}"
             for t_int in sorted(stats["by_type"])]
    detail = f"（{' / '.join(parts)}）" if parts else ""
    print(f"  {'已添加' if stats['apply'] else '计划添加'}: "
          f"{stats['added'] if stats['apply'] else stats['planned']} 部{detail}")
    if stats["new_tags"]:
        print(f"  需补建标签词表行: {', '.join(stats['new_tags'])}")
    if stats["apply"]:
        for tid, cnt in (stats.get("tag_counts") or {}).items():
            print(f"  标签计数 : {tid} = {cnt}")
        print("  提示：已直接写入目标主库 movie_tags；正在运行的展示站进程会在下次访问时按文件变化自动刷新词表。")
    elif stats["planned"]:
        print("  提示：以上为预览结果；确认无误后加 --apply 执行写入。")


def main(argv=None) -> int:
    import argparse
    import sys
    ap = argparse.ArgumentParser(
        description="给 /ltx 条件筛选出的影片批量添加「LTX破解」标签（直接写主库；默认仅预览）")
    from avbook import paths
    default_db = paths.env_data_dir() / "javdb.db"
    ap.add_argument("--db", default=str(default_db), help=f"展示主库 javdb.db（默认 {default_db}）")
    ap.add_argument("--since", default="",
                    help=f"磁力建立日期下限（严格大于，YYYY-MM-DD；默认 {LTX_MAGNET_SINCE}）")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 部（默认 0=全部）")
    ap.add_argument("--apply", action="store_true", help="实际写入主库 movie_tags（不加则只预览）")
    args = ap.parse_args(argv)
    try:
        apply_ltx_tag(args.db, since=args.since, apply=args.apply, limit=args.limit)
    except (ValueError, FileNotFoundError) as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2
    return 0
