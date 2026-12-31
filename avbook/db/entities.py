"""
厂商/系列/导演/片商实体名称与作品数查询（全部显式接收 con）。
"""
from __future__ import annotations
import logging
import sqlite3

from .filters import video_code_where

logger = logging.getLogger(__name__)

_ENTITY_COLS = {
    "director": "director_id",
    "maker": "maker_id",
    "publisher": "publisher_id",
    "series": "series_id",
}


def _attach_entity_names(con, movie: dict) -> dict:
    """给 movies 行补充 director_name/maker_name/publisher_name/series_name（来自 entities 字典）。"""
    for kind, idcol, namecol in (
        ("director", "director_id", "director_name"),
        ("maker", "maker_id", "maker_name"),
        ("series", "series_id", "series_name"),
        ("publisher", "publisher_id", "publisher_name"),
    ):
        eid = (movie.get(idcol) or "").strip() if isinstance(movie.get(idcol), str) \
            else movie.get(idcol)
        if not eid:
            movie[namecol] = ""
            continue
        try:
            row = con.execute(
                "SELECT name FROM entities WHERE kind=? AND entity_id=?",
                (kind, eid)).fetchone()
        except sqlite3.Error as exc:
            logger.warning("实体名称查询失败 %s/%s: %s", kind, eid, exc)
            row = None
        movie[namecol] = (row["name"] if row and row["name"] else "")
    return movie


def get_entity_name(con, kind: str, eid: str) -> str:
    """按 ID 取导演/片商/系列的显示名（取不到时回退 ID）。"""
    if kind == "video_code":
        return eid
    if kind not in _ENTITY_COLS:
        return eid
    try:
        row = con.execute(
            "SELECT name FROM entities WHERE kind=? AND entity_id=?",
            (kind, eid)).fetchone()
    except sqlite3.Error as exc:
        logger.warning("实体名称查询失败 %s/%s: %s", kind, eid, exc)
        row = None
    return (row["name"] if row and row["name"] else eid)


def entity_movie_count(con, kind: str, eid: str, cache, stamp) -> int:
    """导演/片商/系列/番号的作品数（收藏列表展示用）。"""
    if kind == "video_code":
        cond, cparams = video_code_where(eid)

        def _load_code():
            try:
                return con.execute(
                    f"SELECT count(*) FROM movies m WHERE {cond}", cparams).fetchone()[0]
            except sqlite3.Error as exc:
                logger.warning("番号作品数查询失败 %s: %s", eid, exc)
                return 0
        return cache.get_or_load(f"entity_count:{stamp}:video_code:{eid}", _load_code, ttl=600)
    idc = _ENTITY_COLS.get(kind)
    if not idc:
        return 0

    def _load():
        try:
            return con.execute(
                f"SELECT count(*) FROM movies WHERE {idc}=?", (eid,)).fetchone()[0]
        except sqlite3.Error as exc:
            logger.warning("实体作品数查询失败 %s/%s: %s", kind, eid, exc)
            return 0
    return cache.get_or_load(f"entity_count:{stamp}:{kind}:{eid}", _load, ttl=600)


def get_names_and_counts(con, kind: str, eids: "list[str]", cache, stamp) -> "dict[str, dict]":
    """批量查询实体显示名与作品数 {eid: {"name": ..., "movie_count": ...}}（每类 2 条 SQL 消除 N+1）。

    video_code 因需多条件前缀匹配（走 number_letter / number 的 NOCASE 索引），
    沿用带 600s 缓存的单项计数与 ID 名称。
    """
    uniq = list(dict.fromkeys(str(x) for x in (eids or ()) if str(x or "").strip()))
    out: dict = {x: {"name": x, "movie_count": 0} for x in uniq}
    if not uniq:
        return out
    idc = _ENTITY_COLS.get(kind)
    if not idc:
        if kind == "video_code":
            for x in uniq:
                out[x]["movie_count"] = entity_movie_count(con, kind, x, cache, stamp)
        return out
    names: dict = {}
    for i in range(0, len(uniq), 500):
        chunk = uniq[i:i + 500]
        ph = ",".join("?" * len(chunk))
        for eid, nm in con.execute(
                f"SELECT entity_id, name FROM entities WHERE kind=? AND entity_id IN ({ph})",
                [kind] + chunk).fetchall():
            if nm:
                names[str(eid)] = str(nm)
        for eid, c in con.execute(
                f"SELECT {idc}, count(*) FROM movies WHERE {idc} IN ({ph}) GROUP BY {idc}",
                chunk).fetchall():
            k = str(eid)
            if k in out:
                out[k]["movie_count"] = int(c or 0)
    for x in uniq:
        if x in names:
            out[x]["name"] = names[x]
    return out
