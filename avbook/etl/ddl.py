"""ETL DDL 与构建常量：表结构与索引唯一事实来源为包内 avbook/schema.sql。

不再在 Python 中重复维护 CORE_DDL / TAG_DDL / INDEX_SQL；启动时按表名切分
schema.sql 得到核心表 DDL（解析阶段）与标签表 DDL（物化阶段）及各自索引。
"""
from __future__ import annotations
import re
from pathlib import Path
from avbook import paths

ROOT = paths.PROJECT_ROOT
SCHEMA_SQL_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# 源库为配套爬虫项目的主库（movie_raw / magnets / web_ed2k 结构）；默认占位路径，可用 --src 或 JAVDB_CRAWLER_DB 指定
DEFAULT_SRC = paths.env_data_dir() / "javdb_crawler.db"
DEFAULT_DST = paths.env_data_dir() / "javdb.db"
PAGE_SIZE = 8192
SCHEMA_VERSION = "3"
BATCH = 20000

CORE_TABLES = (
    "meta", "movies", "entities", "actors", "movie_actors", "magnets",
    "preview_images", "play_sources", "related_movies",
)
TAG_TABLES = (
    "tags", "tag_aliases", "movie_tags", "panel_items", "concepts", "concept_tags",
)


def _strip_comments(chunk: str) -> str:
    lines = [ln for ln in chunk.splitlines() if not ln.strip().startswith("--")]
    return "\n".join(lines).strip().rstrip(";").strip()


def _load_schema_statements():
    text = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    tables: dict[str, str] = {}
    indexes: list[tuple[str, str, str]] = []  # (index_name, target_table, sql)
    for raw in text.split(";"):
        stmt = _strip_comments(raw)
        if not stmt:
            continue
        m_t = re.match(r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?[\"']?(\w+)", stmt, re.I)
        if m_t:
            tables[m_t.group(1)] = stmt
            continue
        m_i = re.match(r"CREATE INDEX\s+(?:IF NOT EXISTS\s+)?[\"']?(\w+)[\"']?\s+ON\s+[\"']?(\w+)", stmt, re.I)
        if m_i:
            indexes.append((m_i.group(1), m_i.group(2), stmt))
    core_ddl = [tables[t] for t in CORE_TABLES]
    tag_ddl = [tables[t] for t in TAG_TABLES]
    core_idx = [sql for (_in, tbl, sql) in indexes if tbl in CORE_TABLES]
    tag_idx = [sql for (_in, tbl, sql) in indexes if tbl in TAG_TABLES]
    return core_ddl + tag_ddl, [(n, t, s) for n, t, s in indexes], core_ddl, tag_ddl, core_idx, tag_idx


_ALL_DDL, _ALL_INDEXES, CORE_DDL, TAG_DDL, _CORE_IDX, _TAG_IDX = _load_schema_statements()

CORE_DDL = tuple(CORE_DDL)
TAG_DDL = tuple(TAG_DDL)
DDL_STATEMENTS = CORE_DDL + TAG_DDL
CORE_INDEX_SQL = tuple(_CORE_IDX)
TAG_INDEX_SQL = tuple(_TAG_IDX)
INDEX_SQL = CORE_INDEX_SQL + TAG_INDEX_SQL

# 解析阶段旁路标签库（raw_tags 为 ETL 内部中间产物，不在展示库 schema.sql 中）
META_DDL = CORE_DDL[0]
RAW_TAG_DDL = (
    META_DDL,
    """CREATE TABLE raw_tags (
        movie_id TEXT NOT NULL PRIMARY KEY,
        type     INTEGER NOT NULL DEFAULT 0,
        tags     TEXT NOT NULL
    ) WITHOUT ROWID""",
)

# 旧 parsed / 旧目标库升级幂等索引（基于 schema.sql 语句转为 IF NOT EXISTS）
_MAG_LATEST_NAMES = ("idx_movies_type_magnets_at", "idx_movies_magnets_at")
MAGNETS_LATEST_INDEX_SQL = tuple(
    s.replace("CREATE INDEX", "CREATE INDEX IF NOT EXISTS", 1)
    for name, _tbl, s in _ALL_INDEXES if name in _MAG_LATEST_NAMES
)
# 番号前缀匹配（number_letter / number NOCASE）索引：旧库在增量/物化构建时补建
NUMBER_LETTER_INDEX_SQL = tuple(
    s.replace("CREATE INDEX", "CREATE INDEX IF NOT EXISTS", 1)
    for name, _tbl, s in _ALL_INDEXES if name == "idx_movies_number_letter_nc"
)
# 构建时对旧库统一补建的幂等索引
COMPAT_INDEX_SQL = MAGNETS_LATEST_INDEX_SQL + NUMBER_LETTER_INDEX_SQL

MOVIE_INSERT_SQL = (
    "INSERT INTO movies (id, number, number_letter, title, origin_title, summary, "
    "cover_url, thumb_url, duration, release_date, score, type, want_watch_count, "
    "watched_count, reviews_count, comments_count, magnets_count, has_cnsub, "
    "has_preview_video, has_preview_images, can_play, play_subtitle, preview_video_url, "
    "maker_id, publisher_id, series_id, director_id, updated_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

MOVIE_SELECT_SQL = (
    "SELECT m.id, m.number, m.number_letter, m.title, m.origin_title, m.summary, "
    "m.cover_url, m.thumb_url, m.duration, m.release_date, m.score, m.type, "
    "m.want_watch_count, m.watched_count, m.reviews_count, m.comments_count, m.magnets_count, "
    "m.has_cnsub, m.has_preview_video, m.has_preview_images, m.can_play, m.play_subtitle, "
    "m.maker_id, m.maker_name, m.publisher_id, m.publisher_name, m.series_id, m.series_name, "
    "m.director_id, m.director_name, m.preview_video_url, "
    "m.preview_video_fetched_at, m.detail_fetched_at, m.magnets_fetched_at, m.list_seen_at, "
    "mr.detail_z "
    "FROM src.movies m LEFT JOIN src.movie_raw mr ON mr.movie_id = m.id"
)
