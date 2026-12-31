"""
ETL 通用工具：JSON/zlib 解码、类型转换、表信息、raw_tags 写入器、磁力列回填与路径解析。
"""
from __future__ import annotations
import hashlib
import json
import os
import sqlite3
import time
import urllib.parse
import zlib
from pathlib import Path
from avbook import taxonomy
from .ddl import BATCH, PAGE_SIZE

def _ensure_magnets_latest_column(conn: sqlite3.Connection) -> bool:
    """旧库缺少 movies.magnets_latest_at 时补列；返回是否新加了列。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(movies)")}
    if "magnets_latest_at" in cols:
        return False
    conn.execute("ALTER TABLE movies ADD COLUMN magnets_latest_at TEXT")
    return True

def _backfill_magnets_latest(conn: sqlite3.Connection, quiet: bool = False,
                             changed_only: bool = False) -> None:
    """回填 movies.magnets_latest_at = 该影片 magnets 全部行（magnet+ed2k）的 MAX(created_at)；
    空串/空白视为 NULL；changed_only 时只重算 temp.changed 里的影片。"""
    t0 = time.time()
    where = " WHERE id IN (SELECT id FROM temp.changed)" if changed_only else ""
    conn.execute(
        "UPDATE movies SET magnets_latest_at = ("
        " SELECT MAX(NULLIF(TRIM(g.created_at), '')) FROM magnets g "
        " WHERE g.movie_id = movies.id)" + where)
    if not quiet:
        print(f"  {'magnets latest':16s} {'':9s}     {time.time() - t0:6.1f}s")

def _backfill_magnets_counts(conn: sqlite3.Connection, quiet: bool = False,
                             changed_only: bool = False) -> int:
    """按 magnets 表实际行数（magnet+ed2k 全部行）重算 movies.magnets_count。

    以 magnets 表为准，覆盖两类不一致：
    - 磁力后到、源库电影表未同步：0 → 实际行数（之前会被「含磁链」漏掉）；
    - 源库计数 > 0 但 magnets 无行 / 与实际行数不等：按实际行数改写（无行归 0，
      不再被「含磁链」筛出，也不再显示错误的磁力数量）。
    changed_only 时只重算 temp.changed 里的影片。返回被改写的行数。
    """
    t0 = time.time()
    where = " AND id IN (SELECT id FROM temp.changed)" if changed_only else ""
    cur = conn.execute(
        "UPDATE movies SET magnets_count = ("
        " SELECT COUNT(*) FROM magnets g WHERE g.movie_id = movies.id)"
        " WHERE magnets_count <> ("
        " SELECT COUNT(*) FROM magnets g WHERE g.movie_id = movies.id)" + where)
    fixed = max(cur.rowcount, 0)
    if not quiet and fixed:
        print(f"  {'magnets count':16s} {fixed:9d} 行重算  {time.time() - t0:6.1f}s")
    return fixed

def _scrub_magnet_urls(conn: sqlite3.Connection, quiet: bool = False) -> int:
    """旧 parsed / 旧展示库兼容：magnet 的 url 置空（ed2k 保留 url），pikpak_url 一律置空。
    返回置空的行数；已是清理后形态时为 0。"""
    t0 = time.time()
    cur = conn.execute(
        "UPDATE magnets SET url = NULL "
        "WHERE LOWER(COALESCE(type, '')) <> 'ed2k' AND url IS NOT NULL")
    n_url = max(cur.rowcount, 0)
    cur = conn.execute(
        "UPDATE magnets SET pikpak_url = NULL WHERE pikpak_url IS NOT NULL")
    n_pik = max(cur.rowcount, 0)
    changed = n_url + n_pik
    if changed and not quiet:
        print(f"  {'magnets scrub':16s} {changed:9d} 行置空  {time.time() - t0:6.1f}s")
    return changed

def _sqlite_uri(path: Path, mode: str) -> str:
    return "file:" + urllib.parse.quote(path.as_posix(), safe="/:") + f"?mode={mode}"

def _decode_json(blob):
    """zlib 解压 + JSON 解析；失败返回 None。"""
    if not blob:
        return None
    try:
        # json.loads 直接接受 bytes（UTF-8/16/32 自动识别），省一次 decode 拷贝
        obj = json.loads(zlib.decompress(blob))
    except (ValueError, TypeError, zlib.error):  # 坏数据按缺失处理并计数
        return None
    return obj if isinstance(obj, dict) else None

def _text(v):
    if v is None:
        return None
    s = str(v)
    return s if s != "" else None

def _int_or_none(v):
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

def _float_or_none(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def _bool_int(v) -> int:
    return 1 if v else 0

def _clean_id(v):
    if v is None:
        return None
    s = str(v).strip()
    return s or None

def _table_cols(conn: sqlite3.Connection, schema: str, name: str) -> list[str]:
    return [r[1] for r in conn.execute(f'PRAGMA {schema}.table_info("{name}")')]

def _table_exists(conn: sqlite3.Connection, schema: str, name: str) -> bool:
    return conn.execute(
        f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=?",
        (name,)).fetchone() is not None

def _flush(conn: sqlite3.Connection, buf: list, sql: str) -> None:
    if buf:
        conn.executemany(sql, buf)
        buf.clear()

def _taxonomy_digest() -> str:
    """taxonomy/*.toml 内容摘要（前 16 位十六进制），用于判断增量构建时 taxonomy 是否变化。"""
    h = hashlib.sha256()
    for name in ("panels.toml", "aliases.toml", "concepts.toml"):
        p = Path(taxonomy.DIR) / name
        h.update(name.encode("utf-8"))
        h.update(p.read_bytes() if p.exists() else b"")
    return h.hexdigest()[:16]

class _RawTagWriter:
    """解析阶段：把每部影片的原始 tags 缓冲写入标签旁路库 raw_tags（与 taxonomy 无关）。

    tags 列存紧凑 JSON：[[raw_id_or_null, raw_name], ...]，已按原始对去重并跳过空名。
    """

    def __init__(self, conn: sqlite3.Connection, batch: int = BATCH):
        self.conn = conn
        self.buf: list[tuple] = []
        self.batch = batch
        self.total = 0
        self._sql = "INSERT OR REPLACE INTO raw_tags (movie_id, type, tags) VALUES (?, ?, ?)"

    def add(self, movie_id: str, t_int: int, pairs: list) -> None:
        if not pairs:
            return
        self.buf.append((movie_id, t_int,
                         json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))))
        self.total += 1
        if len(self.buf) >= self.batch:
            self.flush()

    def flush(self) -> None:
        if self.buf:
            self.conn.executemany(self._sql, self.buf)
            self.buf.clear()

def _copy_raw(src: Path, raw_dst: Path, *, quiet: bool = False) -> None:
    """可选：把原始 detail_z/list_json/magnets.raw_z 复制到独立 raw 库。"""
    raw_dst = Path(raw_dst).expanduser().resolve()
    raw_dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = raw_dst.with_name(raw_dst.name + ".building")
    if tmp.exists():
        tmp.unlink()
    t0 = time.time()
    conn = sqlite3.connect(_sqlite_uri(tmp, "rwc"), uri=True, timeout=60,
                           isolation_level=None)
    ok = False
    try:
        conn.execute(f"PRAGMA page_size={PAGE_SIZE}")
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("CREATE TABLE movie_raw (movie_id TEXT PRIMARY KEY, detail_z BLOB, "
                     "list_json TEXT) WITHOUT ROWID")
        conn.execute("CREATE TABLE magnets_raw (movie_id TEXT, seq INTEGER, raw_z BLOB, "
                     "PRIMARY KEY (movie_id, seq)) WITHOUT ROWID")
        uri = _sqlite_uri(src, "ro").replace("'", "''")
        # 离线构建专用：只读 ATTACH 源库（运行期服务绝不 ATTACH）
        conn.execute(f"ATTACH DATABASE '{uri}' AS src")
        conn.execute("INSERT INTO movie_raw SELECT movie_id, detail_z, list_json FROM src.movie_raw")
        src_cols = set(_table_cols(conn, "src", "magnets"))
        if "raw_z" in src_cols:
            conn.execute("INSERT INTO magnets_raw SELECT movie_id, seq, raw_z FROM src.magnets")
        conn.execute("DETACH DATABASE src")
        conn.execute("VACUUM")
        ok = True
    finally:
        conn.close()
        if not ok and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    try:
        os.replace(tmp, raw_dst)
    except PermissionError:
        raise SystemExit(f"raw 库已生成在 {tmp}，但无法替换 {raw_dst}，请手动处理。")
    if not quiet:
        print(f"  raw 备份: {raw_dst}（{raw_dst.stat().st_size / 1048576:.1f} MB，"
              f"{time.time() - t0:.1f}s）")

def _new_stats() -> dict:
    return {
        "movies": 0, "missing_detail": 0, "bad_json": 0, "movie_tags": 0,
        "movie_actors": 0, "preview_images": 0, "play_sources": 0,
        "related_movies": 0, "tags": 0, "actors": 0, "entities": 0,
        "magnet_app": 0, "magnet_web": 0,
        "tag_overrides_resolvable": 0, "tag_overrides_skipped": 0,
        "aliases": 0, "panel_items": 0, "panel_item_dropped": 0,
        "concepts": 0, "concept_tags": 0,
    }

def _resolve_user_db(user_db, dst: Path):
    """user_db 语义：None=自动（环境变量/目标库同目录 javdb_user.db）；""=禁用；路径=显式。"""
    if user_db is None:
        env_ud = os.environ.get("JAVDB_SITE_USER_DB")
        return Path(env_ud).expanduser() if env_ud else (dst.parent / "javdb_user.db")
    if str(user_db).strip() == "":
        return None
    return Path(user_db)

def _parsed_paths(dst: Path, parsed_db: "Path | None") -> tuple[Path, Path]:
    """解析产物路径：默认 dst 同目录 javdb_parsed.db + 同名 .tags 旁路库。"""
    parsed = (Path(parsed_db).expanduser().resolve() if parsed_db
              else dst.parent / "javdb_parsed.db")
    tag_db = parsed.with_name(parsed.name + ".tags")
    return parsed, tag_db
