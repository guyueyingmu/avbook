"""预览图压缩 / 还原唯一实现（构建端 ETL 与展示端 db/detail 共用同一正则与规则）。

压缩约定：可推导影片（seq 从 0 连续、URL 前缀与扩展名一致、末尾数字逐张 +1）只保留
seq 最大的一行（seq > 0）；展示端见单行且 seq>0 时反推出 seq=0..seq 的全部 URL。
"""
from __future__ import annotations

import re
import sqlite3
import time

PREVIEW_URL_RE = re.compile(r"^(.*?)(\d+)(\.[A-Za-z0-9]+)$")

DEFAULT_BATCH = 20000


def preview_url_parts(url: str):
    """拆出 (前缀, 数字编号, 扩展名)；不匹配返回 None。"""
    m = PREVIEW_URL_RE.match(str(url or ""))
    if not m:
        return None
    return m.group(1), int(m.group(2)), m.group(3)


def compact_preview_rows(rows: list) -> list:
    """rows: [(seq, url), ...]（按 seq 升序）。返回需要写入的预览图行。"""
    if len(rows) <= 1:
        return rows
    parsed = []
    for seq, url in rows:
        p = preview_url_parts(url)
        if p is None:
            return rows
        parsed.append((seq, p[0], p[1], p[2]))
    prefix, ext = parsed[0][1], parsed[0][3]
    base_num = parsed[0][2]
    for i, (seq, pref, num, ex) in enumerate(parsed):
        if seq != i or pref != prefix or ex != ext or num != base_num + i:
            return rows
    return [rows[-1]]


def derive_preview_urls(seq: int, url: str) -> list[str]:
    """预览图还原：仅存 seq 最大的一行时，按「前缀 + 连续数字 + 扩展名」反推全部 URL。"""
    m = PREVIEW_URL_RE.match(str(url or ""))
    if not m or seq <= 0:
        return [url]
    prefix, num, ext = m.group(1), int(m.group(2)), m.group(3)
    start = num - int(seq)
    if start < 0:
        return [url]
    return [f"{prefix}{start + i}{ext}" for i in range(int(seq) + 1)]


def expand_preview_rows(pairs: "list[tuple[int, str]]") -> list[str]:
    """把 [(seq, url), ...]（已按 seq 排序）还原为完整预览图 URL 列表。"""
    if len(pairs) == 1 and int(pairs[0][0]) > 0:
        return derive_preview_urls(int(pairs[0][0]), str(pairs[0][1]))
    return [str(u) for _s, u in pairs]


def compact_preview_table(conn: sqlite3.Connection, quiet: bool = False,
                          batch: int = DEFAULT_BATCH) -> int:
    """把 preview_images 表整体压缩为混合方案形态（用于物化 parsed 库）。"""
    t0 = time.time()
    before = conn.execute("SELECT COUNT(*) FROM preview_images").fetchone()[0]
    conn.execute("DROP TABLE IF EXISTS preview_images_new")
    conn.execute(
        "CREATE TABLE preview_images_new ("
        "movie_id TEXT NOT NULL, seq INTEGER NOT NULL, url TEXT NOT NULL, "
        "PRIMARY KEY (movie_id, seq)) WITHOUT ROWID")
    sql = "INSERT INTO preview_images_new (movie_id, seq, url) VALUES (?, ?, ?)"
    buf: list = []
    cur_mid = None
    group: list = []
    total = 0

    def flush_group(mid, rows):
        nonlocal total
        for seq, url in compact_preview_rows(rows):
            buf.append((mid, seq, url))
            total += 1
        if len(buf) >= batch:
            conn.executemany(sql, buf)
            buf.clear()

    for mid, seq, url in conn.execute(
            "SELECT movie_id, seq, url FROM preview_images ORDER BY movie_id, seq"):
        if mid != cur_mid:
            if cur_mid is not None:
                flush_group(cur_mid, group)
            cur_mid = mid
            group = []
        group.append((seq, url))
    if cur_mid is not None:
        flush_group(cur_mid, group)
    if buf:
        conn.executemany(sql, buf)
        buf.clear()
    conn.execute("DROP TABLE preview_images")
    conn.execute("ALTER TABLE preview_images_new RENAME TO preview_images")
    if not quiet and before != total:
        print(f"  {'preview compact':16s} {before - total:9d} 行删除  {total} 行保留  "
              f"{time.time() - t0:6.1f}s")
    return total

