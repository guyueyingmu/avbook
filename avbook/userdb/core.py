"""用户库基座：常量、参数校验、连接生命周期、写事务与版本化迁移。

用户库是独立于主库的 WAL 模式 SQLite 文件（data/javdb_user.db），一个 UserStore 实例
绑定一个文件路径；连接、锁与写版本号均归属实例，不使用模块级全局连接。
"""
from __future__ import annotations

from contextlib import contextmanager
import re
import sqlite3
import threading
import time
from pathlib import Path

from avbook.constants import (
    NAVBAR_DEFAULT_ITEMS, NAVBAR_HREF_MAX, NAVBAR_LABEL_MAX, NAVBAR_MAX_ITEMS,
    TOOLBAR_DEFAULT_ITEMS, TOOLBAR_HREF_MAX, TOOLBAR_LABEL_MAX, TOOLBAR_MAX_ITEMS,
)
from avbook.errors import ValidationError

__all__ = [
    "UserCore", "USER_DB_VERSION",
    "MOVIE_ID_RE", "ACTOR_ID_RE", "ENTITY_ID_RE", "ENTITY_KINDS", "LIST_NAME_MAX",
    "PER_PAGE", "FAVORITE_TAGS_MAX_ITEMS", "FAVORITE_TAG_NAME_MAX", "_NAV_HREF_RE",
    "NAVBAR_DEFAULT_ITEMS", "NAVBAR_HREF_MAX", "NAVBAR_LABEL_MAX", "NAVBAR_MAX_ITEMS",
    "TOOLBAR_DEFAULT_ITEMS", "TOOLBAR_HREF_MAX", "TOOLBAR_LABEL_MAX", "TOOLBAR_MAX_ITEMS",
    "_now_ms", "_valid_movie_id", "_valid_actor_id", "_valid_list_id", "_norm_name",
    "_valid_bool", "_valid_entity_kind", "_valid_entity_id", "_valid_tag_id",
]

# ---------------- 常量与校验正则 ----------------
USER_DB_VERSION = 2

MOVIE_ID_RE = re.compile(r"^[A-Za-z0-9]{2,16}$")
ACTOR_ID_RE = re.compile(r"^[A-Za-z0-9]{2,16}$")
ENTITY_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

ENTITY_KINDS = ("director", "maker", "series", "video_code")
LIST_NAME_MAX = 50
PER_PAGE = 40
# 我喜欢的标签：存储 [{tag_id, tag_name}]，tag_name 用于主库重建后兜底解析
FAVORITE_TAGS_MAX_ITEMS = 300
FAVORITE_TAG_NAME_MAX = 100
# 站内路径（单个 / 开头，禁止 // 协议相对地址）或 http(s) 外链
_NAV_HREF_RE = re.compile(r"^(?:/(?!/)\S*|https?://\S+)$")
# action → (标记列, 时间列)
_ACTION_COL = {"want": ("want", "want_at"), "watched": ("watched", "watched_at")}

_SCHEMA_V1_DDL = """
    CREATE TABLE IF NOT EXISTS movie_marks (
      movie_id  TEXT PRIMARY KEY,
      want      INTEGER NOT NULL DEFAULT 0,
      watched   INTEGER NOT NULL DEFAULT 0,
      want_at   INTEGER,
      watched_at INTEGER,
      updated_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS lists (
      id         INTEGER PRIMARY KEY AUTOINCREMENT,
      name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
      created_at INTEGER NOT NULL,
      updated_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS list_items (
      list_id  INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
      movie_id TEXT NOT NULL,
      added_at INTEGER NOT NULL,
      PRIMARY KEY (list_id, movie_id)
    );
    CREATE TABLE IF NOT EXISTS actor_favorites (
      actor_id   TEXT PRIMARY KEY,
      created_at INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS entity_favorites (
      kind       TEXT NOT NULL,
      entity_id  TEXT NOT NULL,
      created_at INTEGER NOT NULL,
      PRIMARY KEY (kind, entity_id)
    );
    CREATE TABLE IF NOT EXISTS movie_tag_overrides (
      movie_id   TEXT NOT NULL,
      tag_id     TEXT NOT NULL,
      tag_name   TEXT NOT NULL DEFAULT '',
      action     TEXT NOT NULL CHECK (action IN ('add','remove')),
      created_at INTEGER NOT NULL,
      updated_at INTEGER NOT NULL,
      PRIMARY KEY (movie_id, tag_id)
    );
    CREATE INDEX IF NOT EXISTS idx_user_tag_overrides_movie ON movie_tag_overrides(movie_id);
    CREATE INDEX IF NOT EXISTS idx_user_marks_want ON movie_marks(want, movie_id);
    CREATE INDEX IF NOT EXISTS idx_user_marks_watched ON movie_marks(watched, movie_id);
    CREATE INDEX IF NOT EXISTS idx_user_items_movie ON list_items(movie_id);
    CREATE INDEX IF NOT EXISTS idx_user_items_list_added ON list_items(list_id, added_at DESC);
    CREATE INDEX IF NOT EXISTS idx_user_actor_favs_created ON actor_favorites(created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_user_entity_favs_created ON entity_favorites(created_at DESC);
    CREATE TABLE IF NOT EXISTS site_settings (
      key        TEXT PRIMARY KEY,
      value      TEXT NOT NULL,
      updated_at INTEGER NOT NULL
    );
"""


def _migrate_schema(con: sqlite3.Connection) -> None:
    """基于 PRAGMA user_version 的版本化用户库迁移。"""
    ver = int(con.execute("PRAGMA user_version").fetchone()[0] or 0)
    if ver < 1:
        con.executescript(_SCHEMA_V1_DDL)
        cols = {r[1] for r in con.execute("PRAGMA table_info(movie_tag_overrides)")}
        if "tag_name" not in cols:
            con.execute(
                "ALTER TABLE movie_tag_overrides ADD COLUMN tag_name TEXT NOT NULL DEFAULT ''")
        ver = 1
    if ver < 2:
        # v2：为按 tag_id 反查覆盖（内存覆盖快照按 tag_id 过滤）提供覆盖索引
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_tag_overrides_tag "
            "ON movie_tag_overrides(tag_id, movie_id, action)")
        ver = 2
    if ver != int(con.execute("PRAGMA user_version").fetchone()[0] or 0):
        con.execute(f"PRAGMA user_version={ver}")


class UserCore:
    """绑定单个用户库文件路径的连接生命周期、RLock、写版本号与写事务。"""

    def __init__(self, db_path) -> None:
        self.db_path = Path(db_path).expanduser().resolve()
        self._lock = threading.RLock()
        self._con: "sqlite3.Connection | None" = None
        self._write_seq = 0

    def _conn(self) -> sqlite3.Connection:
        with self._lock:
            if self._con is None:
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
                con = sqlite3.connect(str(self.db_path), timeout=10, check_same_thread=False,
                                      isolation_level=None)
                con.row_factory = sqlite3.Row
                con.execute("PRAGMA journal_mode=WAL")
                con.execute("PRAGMA synchronous=NORMAL")
                con.execute("PRAGMA foreign_keys=ON")
                con.execute("PRAGMA busy_timeout=8000")
                _migrate_schema(con)
                self._con = con
            return self._con

    def close(self) -> None:
        with self._lock:
            if self._con is not None:
                try:
                    self._con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.Error:
                    pass
                try:
                    self._con.close()
                except sqlite3.Error:
                    pass
                self._con = None

    def ensure_schema(self) -> None:
        with self._lock:
            self._conn()

    @contextmanager
    def _write_tx(self):
        """写事务唯一入口：持锁 → BEGIN IMMEDIATE → 提交 → 锁内自增写版本号；异常回滚。

        版本号自增必须在释放锁之前完成，否则提交与版本自增之间的窗口里其他线程会读到旧版本，
        从而命中过期的覆盖快照 / count 缓存。
        """
        with self._lock:
            con = self._conn()
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
                con.execute("COMMIT")
            except BaseException:
                try:
                    con.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            self._write_seq += 1

    def checkpoint(self) -> None:
        """把 WAL 内容合并回主库文件（服务被强杀后残留的 WAL 在下次启动时收敛）。"""
        with self._lock:
            if self._con is None:
                return
            try:
                self._con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass

    def user_data_version(self) -> tuple:
        """返回 (用户库路径, 进程内写序号, PRAGMA data_version, 文件是否存在)。"""
        with self._lock:
            if self._con is None:
                return (str(self.db_path), self._write_seq, 0, self.db_path.exists())
            ver = int(self._con.execute("PRAGMA data_version").fetchone()[0])
            return (str(self.db_path), self._write_seq, ver, True)

    def backup(self, keep: int = 5) -> "Path | None":
        """使用 SQLite 在线备份 API 将用户库快照到同级 backups/ 目录，仅保留最近 keep 份。"""
        with self._lock:
            src = self._conn()
            backup_dir = self.db_path.parent / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime()) + f"-{int(time.time() * 1000) % 1000:03d}"
            dst_path = backup_dir / f"javdb_user-{stamp}.db"
            dst = sqlite3.connect(str(dst_path), timeout=10)
            try:
                src.backup(dst)
                dst.commit()
            finally:
                dst.close()
        backups = sorted(backup_dir.glob("javdb_user-*.db"), key=lambda p: p.name, reverse=True)
        for old in backups[max(1, keep):]:
            try:
                old.unlink(missing_ok=True)
            except OSError:
                pass
        return dst_path


# ---------------- 纯参数校验器（模块函数） ----------------
def _now_ms() -> int:
    return int(time.time() * 1000)


def _valid_movie_id(movie_id) -> str:
    mid = str(movie_id or "").strip()
    if not MOVIE_ID_RE.fullmatch(mid):
        raise ValidationError("影片 ID 格式不正确")
    return mid


def _valid_actor_id(actor_id) -> str:
    aid = str(actor_id or "").strip()
    if not ACTOR_ID_RE.fullmatch(aid):
        raise ValidationError("演员 ID 格式不正确")
    return aid


def _valid_list_id(list_id) -> int:
    if isinstance(list_id, bool):
        raise ValidationError("清单 ID 不正确")
    try:
        lid = int(list_id)
    except (TypeError, ValueError):
        raise ValidationError("清单 ID 不正确")
    if lid <= 0:
        raise ValidationError("清单 ID 不正确")
    return lid


def _norm_name(name) -> str:
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    if not name:
        raise ValidationError("清单名称不能为空")
    if len(name) > LIST_NAME_MAX:
        raise ValidationError(f"清单名称最多 {LIST_NAME_MAX} 个字")
    if any(ord(ch) < 32 for ch in name):
        raise ValidationError("清单名称包含非法字符")
    return name


def _valid_bool(value, field: str) -> "bool | None":
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if value in (0, 1):
        return bool(value)
    raise ValidationError(f"{field} 必须是布尔值")


def _valid_entity_kind(kind) -> str:
    k = str(kind or "").strip().lower()
    if k not in ENTITY_KINDS:
        raise ValidationError("收藏类型不正确")
    return k


def _valid_entity_id(entity_id) -> str:
    eid = str(entity_id or "").strip()
    if not ENTITY_ID_RE.fullmatch(eid):
        raise ValidationError("实体 ID 格式不正确")
    return eid


def _valid_tag_id(tag_id) -> str:
    tid = str(tag_id or "").strip()
    if not tid or len(tid) > 100 or any(ord(ch) < 32 for ch in tid):
        raise ValidationError("标签 ID 格式不正确")
    return tid
