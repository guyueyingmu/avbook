"""
详情页数据查询：影片、演员、磁力、预览图、相关影片与播放源（全部显式接收 con）。
"""
from __future__ import annotations
import json
import logging
import re
import sqlite3
from avbook.preview import expand_preview_rows
from .entities import _attach_entity_names

logger = logging.getLogger(__name__)


def get_movies_by_ids(con, ids: "list[str]") -> "dict[str, dict]":
    """按 ID 批量取列表卡片所需字段（用于清单/想看/看过的展示）。"""
    if not ids:
        return {}
    out: dict = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        ph = ",".join("?" * len(chunk))
        rows = con.execute(
            f"SELECT m.id, m.number, m.title, m.cover_url, m.thumb_url, m.release_date, "
            f"m.score, m.duration, m.type, m.magnets_count, m.has_cnsub, m.has_preview_images, "
            f"m.has_preview_video, m.can_play, m.reviews_count, m.comments_count, "
            f"m.want_watch_count, m.watched_count "
            f"FROM movies m WHERE m.id IN ({ph})", chunk).fetchall()
        for r in rows:
            d = dict(r)
            out[d["id"]] = d
    return out


def get_movie(con, mid: str) -> "dict | None":
    row = con.execute("SELECT * FROM movies WHERE id=?", (mid,)).fetchone()
    if not row:
        return None
    return _attach_entity_names(con, dict(row))


def get_actors(con, mid: str) -> "list[dict]":
    rows = con.execute(
        "SELECT a.actor_id, a.name, a.gender, a.avatar_url FROM movie_actors ma "
        "JOIN actors a ON a.actor_id=ma.actor_id WHERE ma.movie_id=? "
        "ORDER BY a.gender ASC, a.name ASC", (mid,)).fetchall()
    return [dict(r) for r in rows]


_ED2K_LTX_RE = re.compile(r"(\.[A-Za-z0-9]{1,8})%20LTX(?=\|)", re.IGNORECASE)
_ED2K_NAME_LTX_RE = re.compile(r"(\.[A-Za-z0-9]{1,8})(?:\s+|%20)LTX\s*$", re.IGNORECASE)


def clean_ed2k_url(url: "str | None") -> "str | None":
    """ed2k 链接清理：去掉文件名扩展名后的 `%20LTX`（如 .mp4%20LTX → .mp4）。详情页展示与 LTX 导出共用。"""
    if not url:
        return url
    return _ED2K_LTX_RE.sub(r"\1", url)


def _clean_ed2k_name(name: "str | None") -> "str | None":
    """ed2k 显示文件名清理：去掉扩展名后的 ` LTX` / `%20LTX` 后缀（与链接文件名一致）。"""
    if not name:
        return name
    return _ED2K_NAME_LTX_RE.sub(r"\1", name)


def get_magnets(con, mid: str) -> "list[dict]":
    """统一磁力表 magnets → 与展示层同构的条目列表（含 type/url/tags/pikpak/locked/source）。"""
    rows = con.execute(
        "SELECT seq, type, name, hash, size, cnsub, hd, files_count, created_at, "
        "url, tags_json, pikpak_url, locked, source "
        "FROM magnets WHERE movie_id=? ORDER BY seq", (mid,)).fetchall()
    out = []
    for r in rows:
        itype = (r["type"] or "magnet").lower()
        if itype not in ("magnet", "ed2k"):
            itype = "magnet"
        try:
            tags = json.loads(r["tags_json"] or "[]")
        except (ValueError, TypeError) as exc:
            logger.warning("磁力 tags_json 解析失败 %s: %s", mid, exc)
            tags = []
        if not isinstance(tags, list):
            tags = []
        if not tags:
            if r["hd"]:
                tags.append("高清")
            if r["cnsub"]:
                tags.append("字幕")
            if itype == "ed2k":
                tags.append("ED2K")
        url = r["url"]
        name = r["name"]
        pikpak = None  # 展示站不使用 pikpak_url，一律置空
        if itype != "ed2k":
            # 展示站不使用存储的 magnet url，统一按 hash 派生最短磁链
            url = f"magnet:?xt=urn:btih:{r['hash']}" if r["hash"] else None
        else:
            url = clean_ed2k_url(url)
            name = _clean_ed2k_name(name)
        locked = 1 if (r["locked"] or (itype == "ed2k" and not url)) else 0
        out.append({
            "seq": r["seq"], "type": itype, "name": name, "hash": r["hash"],
            "size": r["size"] or 0, "cnsub": r["cnsub"] or 0, "hd": r["hd"] or 0,
            "files_count": r["files_count"] or 0, "created_at": r["created_at"] or "",
            "tags": tags, "url": url, "pikpak_url": pikpak,
            "locked": locked, "source": r["source"] or "app",
            "placeholder": (r["seq"] == -1),
        })
    return out


def get_preview_images(con, mid: str) -> "list[str]":
    rows = con.execute(
        "SELECT seq, url FROM preview_images WHERE movie_id=? ORDER BY seq", (mid,)).fetchall()
    # 压缩/还原规则统一由 avbook.preview 提供（与构建端一致）
    return expand_preview_rows([(int(r["seq"]), str(r["url"])) for r in rows])


def _related_rows(con, mid: str, kind: str, limit: int = 12) -> "list[dict]":
    rows = con.execute(
        "SELECT m.id, m.number, m.title, m.score, m.release_date, m.thumb_url, m.cover_url "
        "FROM related_movies r JOIN movies m ON m.id=r.rel_id "
        "WHERE r.movie_id=? AND r.kind=? ORDER BY r.seq LIMIT ?",
        (mid, kind, limit)).fetchall()
    return [dict(r) for r in rows]


def get_related(con, mid: str, movie: "dict | None" = None,
                limit: int = 12) -> "tuple[list[dict], list[dict]]":
    """返回 (演员相关, 你可能也喜欢)。related_movies 没有数据时按同演员/同片商回退查询。"""
    actor_rel = _related_rows(con, mid, "actor", limit)
    rel_rel = _related_rows(con, mid, "relative", limit)
    if not actor_rel:
        try:
            rows = con.execute(
                "SELECT DISTINCT m.id, m.number, m.title, m.score, m.release_date, m.thumb_url, m.cover_url "
                "FROM movie_actors ma1 JOIN movie_actors ma2 ON ma2.actor_id=ma1.actor_id "
                "JOIN movies m ON m.id=ma2.movie_id "
                "WHERE ma1.movie_id=? AND m.id<>? ORDER BY m.release_date DESC LIMIT ?",
                (mid, mid, limit)).fetchall()
            actor_rel = [dict(r) for r in rows]
        except sqlite3.Error as exc:
            logger.warning("演员相关影片查询失败 %s: %s", mid, exc)
            actor_rel = []
    if not rel_rel and movie and movie.get("maker_id"):
        try:
            rows = con.execute(
                "SELECT m.id, m.number, m.title, m.score, m.release_date, m.thumb_url, m.cover_url "
                "FROM movies m WHERE m.maker_id=? AND m.id<>? AND m.type=? "
                "ORDER BY m.release_date DESC LIMIT ?",
                (movie["maker_id"], mid, movie.get("type"), limit)).fetchall()
            rel_rel = [dict(r) for r in rows]
        except sqlite3.Error as exc:
            logger.warning("同片商相关影片查询失败 %s: %s", mid, exc)
            rel_rel = []
    return actor_rel, rel_rel


def get_play_sources(con, mid: str) -> "list[dict]":
    try:
        rows = con.execute("SELECT sid, name FROM play_sources WHERE movie_id=? ORDER BY sid", (mid,)).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error as exc:
        logger.warning("播放源查询失败 %s: %s", mid, exc)
        return []
