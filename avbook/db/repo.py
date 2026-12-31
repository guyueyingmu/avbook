"""CatalogRepo：绑定单个主库文件路径的只读查询仓储实例。

- 连接由请求/调用级 session() 独占管理（thread-local 嵌套安全），退出 session 立即关闭，绝不跨线程共享；
- db 子模块查询函数全部显式接收 `con` / `ov` / `catalog`，本类只负责会话、词表与覆盖快照缓存、参数编排；
- 主库始终以 mode=ro + PRAGMA query_only=1 打开，不 ATTACH 用户库。
"""
from __future__ import annotations

import functools
import threading
from contextlib import contextmanager
from pathlib import Path

from avbook import tags_overlay
from avbook.filtering import FilterSpec
from avbook.tagcatalog import TagCatalog

from . import actors, detail, entities, listing, tags
from .cache import BoundedCache
from .connection import open_readonly


def _db_cache_key(path) -> tuple:
    try:
        p = Path(path).expanduser().resolve()
        st = p.stat()
        return (str(p), st.st_mtime_ns, st.st_size)
    except (OSError, TypeError, ValueError):
        return (str(path), 0, 0)


def _in_session(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self.session():
            return fn(self, *args, **kwargs)
    return wrapper


class CatalogRepo:
    """一个实例对应一个主库文件路径；per_page 与覆盖来源通过实例绑定。"""

    def __init__(self, db_path, per_page: int = 40, user_store=None) -> None:
        self.db_path = Path(db_path).expanduser().resolve()
        self.per_page = int(per_page)
        self.user_store = user_store
        self._local = threading.local()
        self._meta_lock = threading.RLock()
        self._catalog_obj: "TagCatalog | None" = None
        self._catalog_stamp: "tuple | None" = None
        self._ov_obj: "tags_overlay.TagOverrideSnapshot | None" = None
        self._ov_key: object = None
        self.query_cache = BoundedCache(maxsize=512, default_ttl=120.0)

    def stamp(self) -> tuple:
        return _db_cache_key(self.db_path)

    def _user_ver(self):
        return self.user_store.user_data_version() if self.user_store is not None else None

    @contextmanager
    def session(self):
        """请求/用例级连接会话：同实例嵌套安全，最外层退出时关闭连接并清理上下文。"""
        cur = getattr(self._local, "con", None)
        if cur is not None:
            self._local.depth += 1
            try:
                yield cur
            finally:
                self._local.depth -= 1
            return
        con = open_readonly(self.db_path)
        self._local.con = con
        self._local.depth = 1
        try:
            yield con
        finally:
            self._local.con = None
            self._local.depth = 0
            try:
                con.close()
            except Exception:
                pass

    def _active_connection(self):
        con = getattr(self._local, "con", None)
        if con is None:
            raise RuntimeError("CatalogRepo 当前没有活动的 session 连接")
        return con

    def fetchall(self, sql: str, params=()) -> list:
        """执行只读 SQL 并返回全部行（自动管理短会话）。"""
        with self.session() as con:
            return con.execute(sql, tuple(params)).fetchall()

    def fetchone(self, sql: str, params=()):
        """执行只读 SQL 并返回第一行或 None（自动管理短会话）。"""
        with self.session() as con:
            return con.execute(sql, tuple(params)).fetchone()

    # ---------------- 词表快照与覆盖快照（实例级缓存） ----------------
    @_in_session
    def catalog(self) -> TagCatalog:
        stamp = self.stamp()
        with self._meta_lock:
            if self._catalog_obj is not None and self._catalog_stamp == stamp:
                return self._catalog_obj
            cat = TagCatalog.from_connection(self._active_connection())
            self._catalog_obj = cat
            self._catalog_stamp = stamp
            self._ov_obj = None  # 主库变更时旧覆盖解析结果同步作废
            self._ov_key = None
            return cat

    @_in_session
    def overrides(self) -> tags_overlay.TagOverrideSnapshot:
        cat = self.catalog()
        uver = self._user_ver()
        vkey = (cat, uver)
        with self._meta_lock:
            if self._ov_obj is not None and self._ov_key == vkey:
                return self._ov_obj
        snap = tags_overlay.build_override_snapshot(
            self._active_connection(), cat, user_store=self.user_store)
        with self._meta_lock:
            # 若加载期间用户版本未变化则发布；已变化则下次调用自然重建
            if self._user_ver() == uver:
                self._ov_obj = snap
                self._ov_key = vkey
                return snap
        return tags_overlay.build_override_snapshot(
            self._active_connection(), self.catalog(), user_store=self.user_store)

    # ---------------- 列表 / 筛选 / 计数 ----------------
    @_in_session
    def query_movies(self, spec: "FilterSpec", page: int = 1, per_page=None, known_total=None,
                     tail: bool = False, cursor=None) -> dict:
        return listing.query_movies(
            self._active_connection(), spec, ov=self.overrides(), catalog=self.catalog(),
            page=page, per_page=self.per_page if per_page is None else per_page,
            known_total=known_total, tail=tail, cursor=cursor)

    @_in_session
    def count_movies(self, spec: "FilterSpec"):
        return listing.count_movies(self._active_connection(), spec,
                                    ov=self.overrides(), catalog=self.catalog())

    @_in_session
    def count_movies_cached(self, spec: "FilterSpec", ttl: float = 120):
        return listing.count_movies_cached(
            self.query_cache, self._active_connection(), spec, ov=self.overrides(),
            catalog=self.catalog(), stamp=self.stamp(), user_ver=self._user_ver(), ttl=ttl)

    def count_movies_peek(self, spec: "FilterSpec", ttl: float = 120):
        return listing.count_movies_peek(self.query_cache, spec, stamp=self.stamp(),
                                         user_ver=self._user_ver())

    @_in_session
    def type_counts(self) -> dict:
        return listing.type_counts(self._active_connection(), self.query_cache, self.stamp())

    @_in_session
    def years_for_type(self, mtype: int) -> list:
        return listing.years_for_type(self._active_connection(), mtype, self.query_cache, self.stamp())

    @_in_session
    def query_ltx_candidates(self, page: int = 1, per_page=None, since=None) -> dict:
        return listing.query_ltx_candidates(
            self._active_connection(), self.catalog(), self.overrides(), page=page,
            per_page=self.per_page if per_page is None else per_page, since=since)

    @_in_session
    def ltx_candidate_ids(self, since=None) -> list:
        return listing.ltx_candidate_ids(self._active_connection(), self.catalog(),
                                         self.overrides(), since)

    # ---------------- 详情 / 实体 / 演员 ----------------
    @_in_session
    def get_movie(self, mid: str):
        return detail.get_movie(self._active_connection(), mid)

    @_in_session
    def get_movies_by_ids(self, ids) -> dict:
        return detail.get_movies_by_ids(self._active_connection(), ids)

    @_in_session
    def get_actors(self, mid: str) -> list:
        return detail.get_actors(self._active_connection(), mid)

    @_in_session
    def get_magnets(self, mid: str) -> list:
        return detail.get_magnets(self._active_connection(), mid)

    @_in_session
    def get_preview_images(self, mid: str) -> list:
        return detail.get_preview_images(self._active_connection(), mid)

    @_in_session
    def get_related(self, mid: str, movie=None, limit: int = 12):
        return detail.get_related(self._active_connection(), mid, movie, limit=limit)

    @_in_session
    def get_play_sources(self, mid: str) -> list:
        return detail.get_play_sources(self._active_connection(), mid)

    @_in_session
    def get_entity_name(self, kind: str, eid: str) -> str:
        return entities.get_entity_name(self._active_connection(), kind, eid)

    @_in_session
    def get_names_and_counts(self, kind: str, eids) -> dict:
        return entities.get_names_and_counts(self._active_connection(), kind, eids,
                                             self.query_cache, self.stamp())

    @_in_session
    def entity_movie_count(self, kind: str, eid: str) -> int:
        return entities.entity_movie_count(self._active_connection(), kind, eid,
                                           self.query_cache, self.stamp())

    @_in_session
    def get_actor(self, aid: str):
        return actors.get_actor(self._active_connection(), aid)

    @_in_session
    def get_actors_by_ids(self, ids) -> dict:
        return actors.get_actors_by_ids(self._active_connection(), ids)

    @_in_session
    def get_movie_counts(self, ids) -> dict:
        return actors.get_movie_counts(self._active_connection(), ids)

    @_in_session
    def actor_movie_count(self, actor_id: str, mtype=None) -> int:
        return actors.actor_movie_count(self._active_connection(), actor_id, mtype,
                                        cache=self.query_cache, stamp=self.stamp())

    @_in_session
    def actor_type_counts(self, actor_id: str) -> dict:
        return actors.actor_type_counts(self._active_connection(), actor_id,
                                        cache=self.query_cache, stamp=self.stamp())

    @_in_session
    def actor_primary_type(self, actor_id: str) -> int:
        return actors.actor_primary_type(self._active_connection(), actor_id,
                                         cache=self.query_cache, stamp=self.stamp())

    @_in_session
    def actor_label_counts(self, actor_id: str, mtype=None) -> dict:
        return actors.actor_label_counts(
            self._active_connection(), actor_id, mtype, ov=self.overrides(),
            catalog=self.catalog(), cache=self.query_cache, stamp=self.stamp())

    @_in_session
    def actor_tag_counts(self, actor_id: str) -> dict:
        return actors.actor_tag_counts(
            self._active_connection(), actor_id, ov=self.overrides(),
            catalog=self.catalog(), cache=self.query_cache, stamp=self.stamp())

    @_in_session
    def actor_result_tag_counts(self, actor_id: str, t_values, mtype=None) -> dict:
        return actors.actor_result_tag_counts(
            self._active_connection(), actor_id, t_values, mtype, ov=self.overrides(),
            catalog=self.catalog(), cache=self.query_cache, stamp=self.stamp())

    # ---------------- 标签展示视图 ----------------
    @_in_session
    def get_base_tag_rows(self, mid: str) -> list:
        return tags.get_base_tag_rows(self._active_connection(), mid)

    @_in_session
    def get_tags(self, mid: str) -> list:
        return tags.get_tags(self._active_connection(), mid, self.overrides(), self.catalog())

    @_in_session
    def get_tag_rows(self, mid: str) -> list:
        return tags.get_tag_rows(self._active_connection(), mid, self.overrides(), self.catalog())

    @_in_session
    def resolve_tag_overrides(self, items, mtype=None) -> dict:
        return tags.resolve_tag_overrides(items, self.catalog(), mtype)

    def tag_view(self, base_rows, ov):
        return tags.tag_view(base_rows, ov, self.catalog())

    @_in_session
    def detail_tag_categories(self, mtype, effective_ids, base_ids) -> list:
        return tags.detail_tag_categories(mtype, effective_ids, base_ids, self.catalog())

    @_in_session
    def favorite_tag_categories(self, selected_ids=()) -> list:
        return tags.favorite_tag_categories(selected_ids, catalog=self.catalog())

    @_in_session
    def tag_cloud(self, limit: int = 48) -> list:
        return tags.tag_cloud(self._active_connection(), limit, self.query_cache, self.stamp())
