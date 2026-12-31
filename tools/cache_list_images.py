#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/cache_list_images.py —— 预缓存某个列表页（到最后一页）所有影片详情页用到的图片。

流程：
  1) 解析列表页 URL（与站点路由一致的路径 + 查询参数），直接查本地主库（--db，默认
     data/javdb.db）用 SQL 收集该列表到最后一页的全部影片 ID（不请求 HTTP、不抓 HTML）；
     路径不支持的列表页可用 --http 退回页面抓取（沿 rel="next" 翻页解析 /v/<id>）；
  2) 按详情页渲染逻辑（render）拼出每部影片详情页会用到的图片 URL：
     封面、预览图、演员头像、相关影片缩略图；
  3) URL 去重后调用 avbook.images.fetch_image() 下载并写入图片磁盘缓存
     data/site_cache/img/<sha1前2位>/<sha1>.bin（与站点 /img 代理共用同一缓存）。

用法：
  .venv\\Scripts\\python.exe tools/cache_list_images.py "http://127.0.0.1:8765/tags?c7=390&page=1"
  .venv\\Scripts\\python.exe tools/cache_list_images.py "http://..." --dry-run      # 只统计不下载
  .venv\\Scripts\\python.exe tools/cache_list_images.py "http://..." --max-pages 5  # 只前 5 页（每页 40 部）
  .venv\\Scripts\\python.exe tools/cache_list_images.py "http://..." --workers 6
  .venv\\Scripts\\python.exe tools/cache_list_images.py "http://..." --no-related --no-avatars
  .venv\\Scripts\\python.exe tools/cache_list_images.py "http://.../lists/1" --http  # 特殊列表走 HTML 抓取
"""
from __future__ import annotations

import argparse
import html as html_mod
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from avbook import images, paths  # noqa: E402
from avbook.db import CatalogRepo  # noqa: E402
from avbook.db.listing import norm_ltx_since  # noqa: E402
from avbook.views.formatting import cover_of, thumb_of  # noqa: E402

DEFAULT_DB = paths.env_data_dir() / "javdb.db"

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_MOVIE_HREF_RE = re.compile(r'href="/v/([A-Za-z0-9]{2,16})"')
_NEXT_A_RE = re.compile(r'<a\b[^>]*\brel="next"[^>]*>', re.IGNORECASE)
_HREF_RE = re.compile(r'\bhref="([^"]+)"', re.IGNORECASE)


def fetch_html(url: str, timeout: float = 30.0) -> str:
    """抓取本地展示站页面 HTML（不走环境变量代理）。"""
    req = urllib.request.Request(url, headers={"User-Agent": "avbook-cache-tool/1.0"})
    with _OPENER.open(req, timeout=timeout) as resp:
        data = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
    return data.decode(charset, "replace")


def extract_movie_ids(html: str) -> "list[str]":
    """从列表页 HTML 中提取 /v/<id> 影片 ID（保序去重）。"""
    out: list[str] = []
    seen: set = set()
    for m in _MOVIE_HREF_RE.finditer(html or ""):
        mid = m.group(1)
        if mid not in seen:
            seen.add(mid)
            out.append(mid)
    return out


def extract_next_url(html: str, base_url: str) -> "str | None":
    """从列表页 HTML 中提取 rel="next" 的翻页链接（解析为绝对 URL）。"""
    m = _NEXT_A_RE.search(html or "")
    if not m:
        return None
    hm = _HREF_RE.search(m.group(0))
    if not hm:
        return None
    href = html_mod.unescape(hm.group(1)).strip()
    if not href:
        return None
    return urllib.parse.urljoin(base_url, href)


def collect_movie_ids(start_url: str, *, max_pages: int = 0,
                      quiet: bool = False) -> "tuple[list[str], int]":
    """沿 rel="next" 翻页抓取列表页，返回 (影片 ID 列表, 实际页数)。"""
    url: "str | None" = start_url
    visited: set = set()
    ids: list[str] = []
    seen: set = set()
    pages = 0
    while url and url not in visited:
        if max_pages and pages >= max_pages:
            break
        visited.add(url)
        pages += 1
        html = fetch_html(url)
        page_ids = extract_movie_ids(html)
        new = 0
        for mid in page_ids:
            if mid not in seen:
                seen.add(mid)
                ids.append(mid)
                new += 1
        if not quiet:
            print(f"[列表] 第 {pages} 页: 本页 {len(page_ids)} 部，新增 {new}，累计 {len(ids)}")
        url = extract_next_url(html, url)
        if url and url in visited:
            break
    return ids, pages


_TAG_KINDS = {"uncensored", "western", "fc2", "anime"}
_ENTITY_ROUTES = {
    "directors": "director_id",
    "makers": "maker_id",
    "publishers": "publisher_id",
    "series": "series_id",
    "video_codes": "video_code",
}
_LIST_PAGE_SIZE = 40  # 站点列表每页 40 部（--max-pages 换算用）


def build_list_state(url: str, repo: CatalogRepo) -> dict:
    """把本地列表页 URL 解析成与站点路由/查询一致的查询规格（与 server 共用 routing 唯一入口）。"""
    from avbook import filter_url
    parsed = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(parsed.path or "/")
    qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    args = {k: v[-1] for k, v in qs.items()}

    if path == "/ltx":
        try:
            page = max(1, int(args.get("page") or 1))
        except (TypeError, ValueError):
            page = 1
        return {"ltx": True, "since": args.get("since") or "", "page": page, "base": "/ltx"}

    with repo.session():
        r = filter_url.resolve_list_request(
            path, args, tag_resolver=repo.catalog(), actor_primary_type_fn=repo.actor_primary_type,
            cookie_header=None, apply_cookie_defaults=True)
    if not r.matched or r.redirect:
        raise ValueError(f"暂不支持的列表页路径：{path}（可用 --http 走页面抓取）")
    return {"ltx": False, "spec": r.spec, "filter_spec": r.spec,
            "page": r.page, "base": (r.spec.effective_base if r.spec else ""),
            "actor_id": r.actor_id}


def collect_movie_ids_sql(url: str, repo: CatalogRepo, *, batch_size: int = 2000,
                          max_items: int = 0, quiet: bool = False) -> dict:
    """直接用 SQL 查主库收集列表全部影片 ID（与站点列表页同查询逻辑，不抓 HTML）。

    返回 {"ids": [...], "batches": N, "source": "sql", "base": ...}。
    """
    spec = build_list_state(url, repo)
    if spec.get("ltx"):
        since_s = norm_ltx_since(spec.get("since"))
        pairs = repo.ltx_candidate_ids(since_s)
        ids = [mid for mid, _t in pairs]
        if max_items:
            ids = ids[:max_items]
        if not quiet:
            print(f"[SQL] /ltx 条件（since={since_s}）：{len(ids)} 部")
        return {"ids": ids, "batches": 1, "source": "sql", "base": "/ltx"}

    filter_spec = spec["spec"]
    start_page = spec["page"]
    # 从第 N 页开始时保持每页 40 的偏移语义；从第 1 页开始用更大 batch 减少查询次数
    per_page = batch_size if start_page <= 1 else _LIST_PAGE_SIZE
    if max_items and start_page <= 1:
        per_page = max(1, min(per_page, max_items))
    ids: list[str] = []
    seen: set = set()
    page = start_page
    batches = 0
    while True:
        res = repo.query_movies(filter_spec, page=page, per_page=per_page)
        items = res.get("items") or []
        new = 0
        for m in items:
            mid = m.get("id")
            if mid and mid not in seen:
                seen.add(mid)
                ids.append(mid)
                new += 1
        batches += 1
        if not quiet:
            print(f"[SQL] 第 {page} 批（每批 {per_page}）：本批 {len(items)} 部，"
                  f"新增 {new}，累计 {len(ids)}")
        if max_items and len(ids) >= max_items:
            ids = ids[:max_items]
            break
        if not res.get("has_next") or not items:
            break
        page += 1
    return {"ids": ids, "batches": batches, "source": "sql",
            "base": spec.get("base")}


def collect_image_urls(movie_ids: "list[str]", repo: CatalogRepo, *,
                       include_related: bool = True,
                       include_avatars: bool = True,
                       quiet: bool = False) -> dict:
    """按详情页逻辑收集每部影片会用到的图片 URL（校验 + 去重）。

    返回 {"urls": [...], "invalid": N, "missing_movies": [...]}。
    """
    urls: list[str] = []
    seen: set = set()
    invalid = 0
    missing: list[str] = []

    def add(raw) -> None:
        nonlocal invalid
        if not raw:
            return
        u = images.validate_url(str(raw))
        if not u:
            invalid += 1
            return
        if u not in seen:
            seen.add(u)
            urls.append(u)

    total = len(movie_ids)
    with repo.session():
        for i, mid in enumerate(movie_ids, 1):
            movie = repo.get_movie(mid)
            if movie is None:
                missing.append(mid)
                continue
            add(cover_of(movie))
            for u in repo.get_preview_images(mid):
                add(u)
            if include_avatars:
                for a in repo.get_actors(mid):
                    add(a.get("avatar_url") or "")
            if include_related:
                rel_actor, rel_relative = repo.get_related(mid, movie)
                for it in rel_actor:
                    add(thumb_of(it))
                for it in rel_relative:
                    add(thumb_of(it))
            if not quiet and (i % 100 == 0 or i == total):
                print(f"[详情] {i}/{total} 部，图片 URL {len(urls)} 个")
    return {"urls": urls, "invalid": invalid, "missing_movies": missing}


def cache_urls(urls: "list[str]", *, cache_dir=None, workers: int = 4,
               quiet: bool = False) -> dict:
    """下载并写入图片缓存；返回统计 {total, already, fetched, failed, failed_urls}。"""
    stats: dict = {"total": len(urls), "already": 0, "fetched": 0,
                   "failed": 0, "failed_urls": []}
    if not urls:
        return stats
    cd = Path(cache_dir).expanduser().resolve() if cache_dir else paths.env_img_cache_dir()
    lock = threading.Lock()
    done = [0]

    def work(u: str) -> None:
        existed = False
        try:
            existed = images._disk_path(u, cd).exists()
        except Exception:  # noqa: BLE001
            pass
        try:
            _data, ct = images.fetch_image(u, cache_dir=cd)
            ok = ct != "image/svg+xml"
        except Exception:  # noqa: BLE001
            ok = False
        with lock:
            done[0] += 1
            if not ok:
                stats["failed"] += 1
                if len(stats["failed_urls"]) < 20:
                    stats["failed_urls"].append(u)
            elif existed:
                stats["already"] += 1
            else:
                stats["fetched"] += 1
            if not quiet and (done[0] % 50 == 0 or done[0] == len(urls)):
                print(f"[下载] {done[0]}/{len(urls)}  新增 {stats['fetched']}  "
                      f"已缓存 {stats['already']}  失败 {stats['failed']}")

    with ThreadPoolExecutor(max_workers=max(1, int(workers or 1))) as ex:
        list(ex.map(work, urls))
    return stats


def cache_list_images(url: str, *, db_path=None, cache_dir=None,
                      max_pages: int = 0, limit_movies: int = 0,
                      workers: int = 4, include_related: bool = True,
                      include_avatars: bool = True, dry_run: bool = False,
                      quiet: bool = False, use_http: bool = False,
                      batch_size: int = 2000) -> dict:
    """主流程：列表页 URL → 影片 ID（默认直接 SQL）→ 详情页图片 URL → 写入图片缓存。"""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"列表页 URL 需为 http(s) 地址：{url}")
    db_path = Path(db_path or DEFAULT_DB).expanduser().resolve()
    if not db_path.is_file():
        raise SystemExit(f"找不到主库：{db_path}")
    cd = Path(cache_dir).expanduser().resolve() if cache_dir else paths.env_img_cache_dir()
    repo = CatalogRepo(db_path)
    t_all = time.time()
    max_items = max_pages * _LIST_PAGE_SIZE if max_pages and max_pages > 0 else 0
    if limit_movies and limit_movies > 0:
        max_items = min(max_items, limit_movies) if max_items else limit_movies
    if use_http:
        ids, pages = collect_movie_ids(url, max_pages=max_pages, quiet=quiet)
        source = "http"
    else:
        res = collect_movie_ids_sql(
            url, repo, batch_size=batch_size, max_items=max_items, quiet=quiet)
        ids, pages, source = res["ids"], res["batches"], res["source"]
    if limit_movies and limit_movies > 0:
        ids = ids[:limit_movies]
    if not quiet:
        unit = "页" if source == "http" else "批"
        print(f"[列表] ({source}) {pages} {unit}，影片 {len(ids)} 部")
    info = collect_image_urls(
        ids, repo, include_related=include_related,
        include_avatars=include_avatars, quiet=quiet)
    urls = info["urls"]
    if not quiet:
        print(f"[图片] 去重后待缓存 {len(urls)} 个 URL"
              f"（非法跳过 {info['invalid']}，库中缺失影片 {len(info['missing_movies'])}）")
    if dry_run:
        result = {"url": url, "source": source, "pages": pages, "movies": len(ids),
                  "urls": len(urls), "invalid": info["invalid"],
                  "missing_movies": info["missing_movies"],
                  "dry_run": True, "elapsed": time.time() - t_all}
        if not quiet:
            print("[预览] --dry-run：未下载任何图片")
        return result
    stats = cache_urls(urls, cache_dir=cd, workers=workers, quiet=quiet)
    result = {"url": url, "source": source, "pages": pages, "movies": len(ids),
              "urls": len(urls), "invalid": info["invalid"],
              "missing_movies": info["missing_movies"],
              "dry_run": False, "cache_dir": str(cd),
              "stats": stats, "elapsed": time.time() - t_all}
    if not quiet:
        print(f"[完成] 共 {len(urls)} 个图片：新增 {stats['fetched']}，"
              f"已缓存 {stats['already']}，失败 {stats['failed']}，"
              f"耗时 {time.time() - t_all:.1f}s")
        print(f"  缓存目录: {cd}")
        if stats["failed_urls"]:
            print("  失败示例:")
            for u in stats["failed_urls"][:5]:
                print(f"    - {u}")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="预缓存某个列表页（到最后一页）所有影片详情页用到的图片（默认直接查主库 SQL）")
    ap.add_argument("url", help="列表页起始 URL，如 http://127.0.0.1:8765/tags?c7=390&page=1")
    ap.add_argument("--db", default=str(DEFAULT_DB),
                    help=f"展示主库 javdb.db（默认 {DEFAULT_DB}）")
    ap.add_argument("--cache-dir", default="",
                    help="图片缓存目录（默认 data/site_cache/img）")
    ap.add_argument("--max-pages", type=int, default=0,
                    help="只处理前 N 页列表（每页 40 部；默认 0=到最后一页）")
    ap.add_argument("--limit-movies", type=int, default=0,
                    help="只处理前 N 部影片（默认 0=全部）")
    ap.add_argument("--workers", type=int, default=4,
                    help="图片下载并发数（默认 4）")
    ap.add_argument("--batch-size", type=int, default=2000,
                    help="SQL 模式每批查询条数（默认 2000）")
    ap.add_argument("--http", action="store_true",
                    help="不解析 URL 查 SQL，改为抓取列表页 HTML 翻页（用于 /lists 等特殊列表）")
    ap.add_argument("--no-related", action="store_true",
                    help="不缓存「演员相关 / 你可能也喜欢」缩略图")
    ap.add_argument("--no-avatars", action="store_true",
                    help="不缓存演员头像")
    ap.add_argument("--dry-run", action="store_true",
                    help="只统计列表页与图片 URL 数量，不下载")
    ap.add_argument("--quiet", action="store_true", help="安静模式（只输出最终结果）")
    args = ap.parse_args(argv)
    try:
        res = cache_list_images(
            args.url, db_path=args.db, cache_dir=args.cache_dir or None,
            max_pages=args.max_pages, limit_movies=args.limit_movies,
            workers=args.workers, include_related=not args.no_related,
            include_avatars=not args.no_avatars, dry_run=args.dry_run,
            quiet=args.quiet, use_http=args.http, batch_size=args.batch_size)
    except ValueError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"执行失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if args.quiet:
        if res.get("dry_run"):
            print(f"source={res['source']} pages={res['pages']} movies={res['movies']} urls={res['urls']}")
        else:
            st = res["stats"]
            print(f"source={res['source']} pages={res['pages']} movies={res['movies']} "
                  f"urls={res['urls']} fetched={st['fetched']} already={st['already']} "
                  f"failed={st['failed']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
