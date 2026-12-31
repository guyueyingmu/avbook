"""LTX 破解下载链接导出（只读主库，输出 CSV 元信息表 + 纯链接 TXT）。

识别规则：`magnets.name` 含 `LTX`（忽略大小写），并排除 `AdultXXX` 里的 `ltx` 子串误匹配
（正则 `(?i)(?<!adu)ltx(?!xx)`；不能用 `\\bLTX\\b`，会漏掉 `restoredLTX模型.mp4` 这类紧贴字母的真 LTX）。

与 `/ltx` 候选页不同：不限制 `created_at`（覆盖全部历史），也不排除已打「LTX破解」标签的影片；
带「LTX破解」标签但库中没有任何 LTX 链接的影片默认不混入正式导出（`--report-unmatched` 可单独输出清单）。
ed2k 链接按详情页展示规则清理扩展名后的 `%20LTX` 后缀（如 `.mp4%20LTX` → `.mp4`，见 `db/detail.py:clean_ed2k_url`）。
"""
from __future__ import annotations

import csv
import logging
import re
import sqlite3
import sys
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from avbook import paths
from avbook.constants import LTX_TAG_NAME
from avbook.db.detail import clean_ed2k_url

logger = logging.getLogger(__name__)

# 链接名中的 LTX 标记（忽略大小写）；`(?<!adu)...(?!xx)` 排除 AdultXXX 的误匹配
LTX_NAME_RE = re.compile(r"(?i)(?<!adu)ltx(?!xx)")

CSV_FIELDS = ["movie_id", "number", "title", "release_date", "link_type", "link",
              "name", "size_mb", "created_at", "seq", "source"]
UNMATCHED_FIELDS = ["movie_id", "number", "title", "release_date", "magnet_count", "candidates"]

FORMATS = ("csv", "txt", "both")
LINK_TYPES = ("all", "magnet", "ed2k")


def is_ltx_link_name(name: Any) -> bool:
    """链接名是否带 LTX 标记（忽略大小写，排除 AdultXXX 误匹配）。"""
    return bool(name) and LTX_NAME_RE.search(str(name)) is not None


def _norm_date(value: Any, label: str) -> str:
    """严格校验 YYYY-MM-DD；留空返回空串。"""
    s = str(value or "").strip()
    if not s:
        return ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise ValueError(f"{label} 需为 YYYY-MM-DD：{s}")
    try:
        time.strptime(s, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"{label} 日期非法：{s}") from exc
    return s


def _default_out_dir() -> Path:
    """默认导出目录：源码检出为 <项目根>/exports，pip 安装后为当前目录 ./exports。"""
    base = paths.PROJECT_ROOT if paths.IS_SOURCE_CHECKOUT else Path.cwd()
    return base / "exports"


def _link_of(itype: str, hash_: Any, url: Any) -> str:
    """按类型派生下载链接：magnet 用 hash 拼最短磁链；ed2k 用 url 并清理扩展名后的 `%20LTX`（同详情页展示规则）。"""
    if itype == "ed2k":
        return str(clean_ed2k_url(str(url or "").strip()) or "")
    h = str(hash_ or "").strip()
    return f"magnet:?xt=urn:btih:{h}" if h else ""


def _query_ltx_rows(con: sqlite3.Connection, *, link_type: str = "all",
                    since: str = "", until: str = "") -> tuple[list[dict], int, int]:
    """查询并精筛 LTX 链接行；返回 (rows, 误匹配跳过数, 无可用链接跳过数)。"""
    sql = (
        "SELECT g.movie_id, g.seq, g.type, g.name, g.hash, g.size, g.created_at, g.url, g.source, "
        "m.number, m.title, m.release_date "
        "FROM magnets g LEFT JOIN movies m ON m.id = g.movie_id "
        "WHERE g.name LIKE '%LTX%'"
    )
    params: list[Any] = []
    if link_type != "all":
        sql += " AND g.type = ?"
        params.append(link_type)
    if since:
        sql += " AND g.created_at >= ?"
        params.append(since)
    if until:
        sql += " AND g.created_at <= ?"
        params.append(until)
    sql += " ORDER BY COALESCE(m.release_date, '') DESC, g.movie_id, g.created_at DESC, g.seq"
    rows: list[dict] = []
    skipped_fp = 0
    skipped_no_link = 0
    for r in con.execute(sql, params):
        name = r["name"]
        if not is_ltx_link_name(name):
            skipped_fp += 1
            continue
        itype = (r["type"] or "magnet").lower()
        link = _link_of(itype, r["hash"], r["url"])
        if not link:
            skipped_no_link += 1
            continue
        rows.append({
            "movie_id": str(r["movie_id"]),
            "number": r["number"] or "",
            "title": r["title"] or "",
            "release_date": r["release_date"] or "",
            "link_type": itype,
            "link": link,
            "name": name or "",
            "size_mb": r["size"] if r["size"] is not None else "",
            "created_at": r["created_at"] or "",
            "seq": r["seq"],
            "source": r["source"] or "",
        })
    return rows, skipped_fp, skipped_no_link


def _one_per_movie(rows: list[dict], prefer: str = "") -> list[dict]:
    """每部影片只保留一条：默认最新（created_at 降序、seq 升序）；prefer 指定类型时优先该类型。"""
    picked: dict[str, dict] = {}
    for row in rows:  # 已按 release_date DESC, movie_id, created_at DESC, seq 排序
        mid = row["movie_id"]
        if mid not in picked:
            picked[mid] = row
        elif prefer and picked[mid]["link_type"] != prefer and row["link_type"] == prefer:
            picked[mid] = row
    return list(picked.values())


def _ltx_movie_ids(con: sqlite3.Connection) -> set[str]:
    """库中拥有至少一条 LTX 链接（与导出同规则）的影片 ID 集合。"""
    ids: set[str] = set()
    for r in con.execute("SELECT movie_id, name FROM magnets WHERE name LIKE '%LTX%'"):
        if is_ltx_link_name(r["name"]):
            ids.add(str(r["movie_id"]))
    return ids


def _tagged_without_ltx(con: sqlite3.Connection) -> list[dict]:
    """带「LTX破解」标签但库中没有任何 LTX 链接的影片（附该片全部磁力，供人工核对）。"""
    tag_movies = {str(r[0]) for r in con.execute(
        "SELECT DISTINCT mt.movie_id FROM movie_tags mt JOIN tags t ON t.tag_id = mt.tag_id "
        "WHERE t.name = ?", (LTX_TAG_NAME,))}
    only = sorted(tag_movies - _ltx_movie_ids(con))
    out: list[dict] = []
    for mid in only:
        m = con.execute("SELECT number, title, release_date FROM movies WHERE id = ?", (mid,)).fetchone()
        mags = con.execute(
            "SELECT type, name, hash, url FROM magnets WHERE movie_id = ? ORDER BY seq", (mid,)).fetchall()
        parts = []
        for g in mags:
            itype = (g["type"] or "magnet").lower()
            link = _link_of(itype, g["hash"], g["url"])
            parts.append(f"[{itype}] {g['name'] or ''} => {link}")
        out.append({
            "movie_id": mid,
            "number": (m["number"] if m else "") or "",
            "title": (m["title"] if m else "") or "",
            "release_date": (m["release_date"] if m else "") or "",
            "magnet_count": len(mags),
            "candidates": " | ".join(parts),
        })
    out.sort(key=lambda x: (x["release_date"], x["movie_id"]), reverse=True)
    return out


def _write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _write_links_txt(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(r["link"] + "\n")


def _write_with_fallback(path: Path, write_fn: Callable[[Path], None]) -> Path:
    """写文件；目标被其他程序占用（如 Excel 打开着）时依次尝试 name_2、name_3…，返回实际写入路径。"""
    last_exc: Exception | None = None
    for i in range(1, 51):
        cand = path if i == 1 else path.with_name(f"{path.stem}_{i}{path.suffix}")
        try:
            write_fn(cand)
            return cand
        except PermissionError as exc:
            last_exc = exc
    raise PermissionError(f"输出文件被占用，无法写入：{path}（{last_exc}）")


def export_ltx_links(db_path, *, out_dir=None, fmt: str = "both", link_type: str = "all",
                     since: str = "", until: str = "", one_per_movie: bool = False,
                     prefer: str = "", report_unmatched: bool = False,
                     quiet: bool = False) -> dict:
    """只读主库导出 LTX 破解下载链接；返回统计信息 dict。"""
    db_path = Path(db_path).expanduser().resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"找不到主库：{db_path}")
    if fmt not in FORMATS:
        raise ValueError(f"--format 只能是 {'/'.join(FORMATS)}：{fmt}")
    if link_type not in LINK_TYPES:
        raise ValueError(f"--type 只能是 {'/'.join(LINK_TYPES)}：{link_type}")
    prefer_s = str(prefer or "").strip().lower()
    if prefer_s and prefer_s not in ("magnet", "ed2k"):
        raise ValueError(f"--prefer 只能是 magnet 或 ed2k：{prefer}")
    if prefer_s and link_type != "all" and prefer_s != link_type:
        raise ValueError(f"--prefer {prefer_s} 与 --type {link_type} 冲突")
    since_s = _norm_date(since, "--since")
    until_s = _norm_date(until, "--until")
    if since_s and until_s and since_s > until_s:
        raise ValueError(f"--since（{since_s}）不能晚于 --until（{until_s}）")

    out_dir = Path(out_dir).expanduser() if out_dir else _default_out_dir()
    out_dir.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows, skipped_fp, skipped_no_link = _query_ltx_rows(
            con, link_type=link_type, since=since_s, until=until_s)
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["movie_id"]] = counts.get(r["movie_id"], 0) + 1
        multi = sum(1 for c in counts.values() if c >= 2)
        if one_per_movie:
            rows = _one_per_movie(rows, prefer_s)
        by_type = {"magnet": 0, "ed2k": 0}
        for r in rows:
            if r["link_type"] in by_type:
                by_type[r["link_type"]] += 1
        unmatched = _tagged_without_ltx(con)
    finally:
        con.close()

    stamp = date.today().strftime("%Y%m%d")
    files: list[str] = []
    if fmt in ("csv", "both"):
        p = _write_with_fallback(out_dir / f"ltx_links_{stamp}.csv",
                                 lambda q: _write_csv(q, rows, CSV_FIELDS))
        files.append(str(p))
    if fmt in ("txt", "both"):
        p = _write_with_fallback(out_dir / f"ltx_links_{stamp}.txt",
                                 lambda q: _write_links_txt(q, rows))
        files.append(str(p))
    unmatched_file = ""
    if report_unmatched:
        p = _write_with_fallback(out_dir / "ltx_tagged_without_ltx_links.csv",
                                 lambda q: _write_csv(q, unmatched, UNMATCHED_FIELDS))
        unmatched_file = str(p)

    stats = {
        "db": str(db_path), "out_dir": str(out_dir), "files": files,
        "links": len(rows), "movies": len({r["movie_id"] for r in rows}),
        "by_type": by_type, "multi_movie": multi,
        "one_per_movie": bool(one_per_movie), "prefer": prefer_s,
        "link_type": link_type, "since": since_s, "until": until_s,
        "skipped_false_positive": skipped_fp, "skipped_no_link": skipped_no_link,
        "tagged_without_ltx": len(unmatched), "unmatched_file": unmatched_file,
    }
    if not quiet:
        _print_report(stats)
    return stats


def _print_report(stats: dict) -> None:
    print("[导出完成]")
    print(f"  主库     : {stats['db']}")
    print("  识别规则 : magnets.name 含 LTX（忽略大小写，排除 AdultXXX 误匹配）")
    print(f"  导出链接 : {stats['links']} 条（magnet {stats['by_type']['magnet']} / "
          f"ed2k {stats['by_type']['ed2k']}），涉及 {stats['movies']} 部影片")
    if stats["one_per_movie"]:
        extra = f"（优先 {stats['prefer']}）" if stats["prefer"] else "（默认取最新）"
        print(f"  每部一条 : 是{extra}")
    else:
        print(f"  一部多条 : {stats['multi_movie']} 部（加 --one-per-movie 可每部只取一条）")
    skipped = []
    if stats["skipped_false_positive"]:
        skipped.append(f"误匹配 {stats['skipped_false_positive']} 条")
    if stats["skipped_no_link"]:
        skipped.append(f"无可用链接 {stats['skipped_no_link']} 条")
    if skipped:
        print(f"  跳过     : {'，'.join(skipped)}")
    for f in stats["files"]:
        print(f"  输出文件 : {f}")
    if stats["unmatched_file"]:
        print(f"  标签无链接清单 : {stats['unmatched_file']}（{stats['tagged_without_ltx']} 部）")
    else:
        print(f"  标签无链接: {stats['tagged_without_ltx']} 部影片带「{LTX_TAG_NAME}」标签但库中没有 LTX 链接"
              "（未混入导出；加 --report-unmatched 可单独输出清单）")


def main(argv=None) -> int:
    import argparse
    default_db = paths.env_data_dir() / "javdb.db"
    ap = argparse.ArgumentParser(
        description="导出主库中所有 LTX 破解下载链接（只读主库；每部电影只导出 LTX 链接）")
    ap.add_argument("--db", default=str(default_db), help=f"展示主库 javdb.db（默认 {default_db}）")
    ap.add_argument("--out-dir", default="", help=f"输出目录（默认 {_default_out_dir()}）")
    ap.add_argument("--format", default="both", choices=FORMATS,
                    help="输出格式：csv（带影片/链接元信息）、txt（纯链接每行一条）或 both（默认）")
    ap.add_argument("--type", dest="link_type", default="all", choices=LINK_TYPES,
                    help="链接类型过滤：all（默认）/ magnet / ed2k")
    ap.add_argument("--one-per-movie", action="store_true",
                    help="每部电影只导出最新一条 LTX 链接（默认导出该片全部 LTX 链接）")
    ap.add_argument("--prefer", default=None, choices=("magnet", "ed2k"),
                    help="配合 --one-per-movie：优先选 magnet 或 ed2k，没有该类型时退回最新一条")
    ap.add_argument("--since", default="", help="磁力建立日期下限（含当天，YYYY-MM-DD；默认不限）")
    ap.add_argument("--until", default="", help="磁力建立日期上限（含当天，YYYY-MM-DD；默认不限）")
    ap.add_argument("--report-unmatched", action="store_true",
                    help="额外输出带「LTX破解」标签但库中没有 LTX 链接的影片清单 CSV")
    ap.add_argument("--quiet", action="store_true", help="不打印统计报告")
    args = ap.parse_args(argv)
    try:
        export_ltx_links(
            args.db, out_dir=args.out_dir or None, fmt=args.format, link_type=args.link_type,
            since=args.since, until=args.until, one_per_movie=args.one_per_movie,
            prefer=args.prefer or "", report_unmatched=args.report_unmatched, quiet=args.quiet)
    except (ValueError, FileNotFoundError) as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2
    return 0
