"""UserStore：绑定单个用户库文件的实例，承载全部个人库用例。

覆盖：想看/看过标记、自定义清单、演员与实体收藏、我喜欢的标签、导航栏/工具栏设置、
影片标签覆盖（add/remove 净差异）。所有写操作走继承自 UserCore 的 `_write_tx()`，
提交与写版本号自增在同一把锁内完成。
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3

from avbook import config as theme_config
from avbook.constants import default_toolbar_items
from avbook.errors import ConflictError, NotFoundError, ValidationError

from .core import (
    FAVORITE_TAG_NAME_MAX, FAVORITE_TAGS_MAX_ITEMS, NAVBAR_DEFAULT_ITEMS, NAVBAR_HREF_MAX,
    NAVBAR_LABEL_MAX, NAVBAR_MAX_ITEMS, PER_PAGE, TOOLBAR_LABEL_MAX, TOOLBAR_MAX_ITEMS,
    _ACTION_COL, _NAV_HREF_RE, UserCore, _norm_name, _now_ms, _valid_actor_id, _valid_bool,
    _valid_entity_id, _valid_entity_kind, _valid_list_id, _valid_movie_id, _valid_tag_id,
)

logger = logging.getLogger(__name__)


class UserStore(UserCore):
    """一个实例对应一个用户库文件；连接、锁与写版本号均归属实例。"""

    # ======================== 想看 / 看过 ========================
    def get_mark(self, movie_id) -> dict:
        mid = _valid_movie_id(movie_id)
        with self._lock:
            row = self._conn().execute(
                "SELECT want, watched FROM movie_marks WHERE movie_id=?", (mid,)).fetchone()
        return {
            "id": mid,
            "want": bool(row["want"]) if row else False,
            "watched": bool(row["watched"]) if row else False,
        }

    def set_mark(self, movie_id, action: str, value=None) -> dict:
        """设置/切换想看或看过。value 为空时取反当前状态。"""
        mid = _valid_movie_id(movie_id)
        if action not in _ACTION_COL:
            raise ValidationError("action 只能是 want 或 watched")
        value = _valid_bool(value, "value")
        col, at_col = _ACTION_COL[action]
        now = _now_ms()
        with self._write_tx() as con:
            row = con.execute(
                f"SELECT {col} FROM movie_marks WHERE movie_id=?", (mid,)).fetchone()
            current = bool(row[col]) if row else False
            newval = (not current) if value is None else value
            if row:
                con.execute(
                    f"UPDATE movie_marks SET {col}=?, {at_col}=?, updated_at=? WHERE movie_id=?",
                    (1 if newval else 0, now if newval else None, now, mid))
            else:
                con.execute(
                    f"INSERT INTO movie_marks (movie_id, {col}, {at_col}, updated_at) VALUES (?,?,?,?)",
                    (mid, 1 if newval else 0, now if newval else None, now))
        return self.get_mark(mid)

    def mark_counts(self) -> dict:
        with self._lock:
            con = self._conn()
            want = con.execute("SELECT count(*) FROM movie_marks WHERE want=1").fetchone()[0]
            watched = con.execute("SELECT count(*) FROM movie_marks WHERE watched=1").fetchone()[0]
        return {"want": want, "watched": watched}

    def marked_page(self, action: str, page: int = 1, per_page: int = PER_PAGE) -> dict:
        """想看 / 看过 集合分页，按标记时间倒序。"""
        if action not in _ACTION_COL:
            raise ValidationError("action 只能是 want 或 watched")
        col, at_col = _ACTION_COL[action]
        page = max(1, int(page or 1))
        offset = (page - 1) * per_page
        with self._lock:
            con = self._conn()
            total = con.execute(f"SELECT count(*) FROM movie_marks WHERE {col}=1").fetchone()[0]
            rows = con.execute(
                f"SELECT movie_id FROM movie_marks WHERE {col}=1 "
                f"ORDER BY {at_col} DESC, movie_id ASC LIMIT ? OFFSET ?",
                (per_page + 1, offset)).fetchall()
        ids = [r[0] for r in rows]
        has_next = len(ids) > per_page
        return {"ids": ids[:per_page], "page": page, "total": total, "has_next": has_next}

    # ======================== 自定义清单 ========================
    def lists_with_counts(self) -> "list[dict]":
        with self._lock:
            rows = self._conn().execute(
                "SELECT l.id, l.name, l.created_at, l.updated_at, "
                "(SELECT count(*) FROM list_items i WHERE i.list_id=l.id) AS count "
                "FROM lists l ORDER BY l.created_at ASC, l.id ASC").fetchall()
        return [dict(r) for r in rows]

    def get_list(self, list_id) -> "dict | None":
        lid = _valid_list_id(list_id)
        with self._lock:
            row = self._conn().execute(
                "SELECT l.id, l.name, l.created_at, l.updated_at, "
                "(SELECT count(*) FROM list_items i WHERE i.list_id=l.id) AS count "
                "FROM lists l WHERE l.id=?", (lid,)).fetchone()
        return dict(row) if row else None

    def create_list(self, name) -> dict:
        name = _norm_name(name)
        now = _now_ms()
        with self._write_tx() as con:
            try:
                cur = con.execute(
                    "INSERT INTO lists (name, created_at, updated_at) VALUES (?,?,?)",
                    (name, now, now))
            except sqlite3.IntegrityError:
                raise ConflictError("已存在同名清单")
            lid = cur.lastrowid
        return {"id": lid, "name": name, "count": 0, "created_at": now, "updated_at": now}

    def rename_list(self, list_id, name) -> dict:
        lid = _valid_list_id(list_id)
        name = _norm_name(name)
        with self._write_tx() as con:
            if not con.execute("SELECT 1 FROM lists WHERE id=?", (lid,)).fetchone():
                raise NotFoundError("清单不存在")
            try:
                con.execute("UPDATE lists SET name=?, updated_at=? WHERE id=?",
                            (name, _now_ms(), lid))
            except sqlite3.IntegrityError:
                raise ConflictError("已存在同名清单")
        return self.get_list(lid) or {}

    def delete_list(self, list_id) -> dict:
        lid = _valid_list_id(list_id)
        with self._write_tx() as con:
            con.execute("DELETE FROM list_items WHERE list_id=?", (lid,))
            cur = con.execute("DELETE FROM lists WHERE id=?", (lid,))
            if cur.rowcount == 0:
                raise NotFoundError("清单不存在")
        return {"deleted": True, "id": lid}

    def movie_lists(self, movie_id) -> "list[dict]":
        """某部影片所在的所有清单 [{id, name}]。"""
        mid = _valid_movie_id(movie_id)
        with self._lock:
            rows = self._conn().execute(
                "SELECT l.id, l.name FROM list_items i JOIN lists l ON l.id=i.list_id "
                "WHERE i.movie_id=? ORDER BY l.created_at ASC, l.id ASC", (mid,)).fetchall()
        return [dict(r) for r in rows]

    def toggle_list_item(self, movie_id, list_id, add=None) -> dict:
        """将影片加入/移出清单；add 为空时按当前状态取反。"""
        mid = _valid_movie_id(movie_id)
        lid = _valid_list_id(list_id)
        add = _valid_bool(add, "add")
        now = _now_ms()
        with self._write_tx() as con:
            if not con.execute("SELECT 1 FROM lists WHERE id=?", (lid,)).fetchone():
                raise NotFoundError("清单不存在")
            exists = con.execute(
                "SELECT 1 FROM list_items WHERE list_id=? AND movie_id=?", (lid, mid)).fetchone() is not None
            target = (not exists) if add is None else add
            if target and not exists:
                con.execute(
                    "INSERT INTO list_items (list_id, movie_id, added_at) VALUES (?,?,?)",
                    (lid, mid, now))
                con.execute("UPDATE lists SET updated_at=? WHERE id=?", (now, lid))
            elif not target and exists:
                con.execute(
                    "DELETE FROM list_items WHERE list_id=? AND movie_id=?", (lid, mid))
                con.execute("UPDATE lists SET updated_at=? WHERE id=?", (now, lid))
            count = con.execute(
                "SELECT count(*) FROM list_items WHERE list_id=?", (lid,)).fetchone()[0]
        return {"in_list": target, "count": count}

    def list_items_page(self, list_id, page: int = 1, per_page: int = PER_PAGE) -> dict:
        """清单内影片分页，按加入时间倒序。"""
        lid = _valid_list_id(list_id)
        page = max(1, int(page or 1))
        offset = (page - 1) * per_page
        with self._lock:
            con = self._conn()
            total = con.execute(
                "SELECT count(*) FROM list_items WHERE list_id=?", (lid,)).fetchone()[0]
            rows = con.execute(
                "SELECT movie_id FROM list_items WHERE list_id=? "
                "ORDER BY added_at DESC, movie_id ASC LIMIT ? OFFSET ?",
                (lid, per_page + 1, offset)).fetchall()
        ids = [r[0] for r in rows]
        has_next = len(ids) > per_page
        return {"ids": ids[:per_page], "page": page, "total": total, "has_next": has_next}

    # ======================== 演员 / 实体收藏 ========================
    def is_actor_favorite(self, actor_id) -> bool:
        aid = _valid_actor_id(actor_id)
        with self._lock:
            return self._conn().execute(
                "SELECT 1 FROM actor_favorites WHERE actor_id=?", (aid,)).fetchone() is not None

    def set_actor_favorite(self, actor_id, value=None) -> dict:
        """收藏/取消收藏演员；value 为空时按当前状态取反。"""
        aid = _valid_actor_id(actor_id)
        value = _valid_bool(value, "value")
        now = _now_ms()
        with self._write_tx() as con:
            exists = con.execute(
                "SELECT 1 FROM actor_favorites WHERE actor_id=?", (aid,)).fetchone() is not None
            target = (not exists) if value is None else value
            if target and not exists:
                con.execute(
                    "INSERT INTO actor_favorites (actor_id, created_at) VALUES (?,?)",
                    (aid, now))
            elif not target and exists:
                con.execute("DELETE FROM actor_favorites WHERE actor_id=?", (aid,))
        return {"actor_id": aid, "favorited": target}

    def actor_favorites(self) -> "list[dict]":
        """全部收藏演员（按收藏时间倒序）。"""
        with self._lock:
            rows = self._conn().execute(
                "SELECT actor_id, created_at FROM actor_favorites "
                "ORDER BY created_at DESC, actor_id ASC").fetchall()
        return [dict(r) for r in rows]

    def is_entity_favorite(self, kind, entity_id) -> bool:
        k = _valid_entity_kind(kind)
        eid = _valid_entity_id(entity_id)
        with self._lock:
            return self._conn().execute(
                "SELECT 1 FROM entity_favorites WHERE kind=? AND entity_id=?",
                (k, eid)).fetchone() is not None

    def set_entity_favorite(self, kind, entity_id, value=None) -> dict:
        """收藏/取消收藏导演、片商、系列；value 为空时按当前状态取反。"""
        k = _valid_entity_kind(kind)
        eid = _valid_entity_id(entity_id)
        value = _valid_bool(value, "value")
        now = _now_ms()
        with self._write_tx() as con:
            exists = con.execute(
                "SELECT 1 FROM entity_favorites WHERE kind=? AND entity_id=?",
                (k, eid)).fetchone() is not None
            target = (not exists) if value is None else value
            if target and not exists:
                con.execute(
                    "INSERT INTO entity_favorites (kind, entity_id, created_at) VALUES (?,?,?)",
                    (k, eid, now))
            elif not target and exists:
                con.execute(
                    "DELETE FROM entity_favorites WHERE kind=? AND entity_id=?", (k, eid))
        return {"kind": k, "entity_id": eid, "favorited": target}

    def entity_favorites(self, kind=None) -> "list[dict]":
        """收藏的实体列表（按收藏时间倒序）；kind 为空时返回全部类型。"""
        with self._lock:
            if kind is None:
                rows = self._conn().execute(
                    "SELECT kind, entity_id, created_at FROM entity_favorites "
                    "ORDER BY created_at DESC, kind ASC, entity_id ASC").fetchall()
            else:
                k = _valid_entity_kind(kind)
                rows = self._conn().execute(
                    "SELECT kind, entity_id, created_at FROM entity_favorites "
                    "WHERE kind=? ORDER BY created_at DESC, entity_id ASC", (k,)).fetchall()
        return [dict(r) for r in rows]

    # ======================== 我喜欢的标签（site_settings.favorite_tags） ========================
    @staticmethod
    def _clean_favorite_tags(items) -> list[dict]:
        """校验并规范化喜欢的标签列表：[{tag_id, tag_name}]（按 tag_id 去重）。"""
        if not isinstance(items, (list, tuple)):
            raise ValidationError("喜欢的标签格式不正确")
        if len(items) > FAVORITE_TAGS_MAX_ITEMS:
            raise ValidationError(f"喜欢的标签最多 {FAVORITE_TAGS_MAX_ITEMS} 个")
        out: list[dict] = []
        seen: set = set()
        for it in items:
            if not isinstance(it, dict):
                raise ValidationError("喜欢的标签格式不正确")
            tid = _valid_tag_id(it.get("tag_id"))
            if tid in seen:
                continue
            seen.add(tid)
            name = re.sub(r"\s+", " ", str(it.get("tag_name") or "")).strip()
            if any(ord(ch) < 32 for ch in name):
                raise ValidationError("标签名包含非法字符")
            if len(name) > FAVORITE_TAG_NAME_MAX:
                name = name[:FAVORITE_TAG_NAME_MAX]
            out.append({"tag_id": tid, "tag_name": name})
        return out

    def get_favorite_tags(self) -> list[dict]:
        """我喜欢的标签列表；未配置时返回空列表。"""
        with self._lock:
            row = self._conn().execute(
                "SELECT value FROM site_settings WHERE key='favorite_tags'").fetchone()
        if row is None:
            return []
        try:
            return self._clean_favorite_tags(json.loads(row["value"]))
        except (ValueError, TypeError) as exc:  # 损坏的配置回退空列表
            logger.warning("favorite_tags 配置损坏，回退空列表: %s", exc)
            return []

    def save_favorite_tags(self, items) -> list[dict]:
        """保存我喜欢的标签（整体替换）；返回规范化后的列表。"""
        cleaned = self._clean_favorite_tags(items)
        now = _now_ms()
        with self._write_tx() as con:
            con.execute(
                "INSERT INTO site_settings (key, value, updated_at) VALUES ('favorite_tags', ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (json.dumps(cleaned, ensure_ascii=False), now))
        return cleaned

    # ======================== 站点设置：导航栏 / 工具栏 ========================
    @staticmethod
    def _clean_link_items(items, *, max_items: int, max_label: int, noun: str) -> list[dict]:
        """校验并规范化链接按钮列表：[{label, href}]。"""
        if not isinstance(items, (list, tuple)):
            raise ValidationError(f"{noun}项目格式不正确")
        if len(items) > max_items:
            raise ValidationError(f"{noun}项目最多 {max_items} 个")
        out: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                raise ValidationError(f"{noun}项目格式不正确")
            label = re.sub(r"\s+", " ", str(it.get("label") or "")).strip()
            href = str(it.get("href") or "").strip()
            if not label:
                raise ValidationError(f"{noun}标签不能为空")
            if len(label) > max_label:
                raise ValidationError(f"{noun}标签最多 {max_label} 个字")
            if any(ord(ch) < 32 for ch in label):
                raise ValidationError(f"{noun}标签包含非法字符")
            if not href:
                raise ValidationError(f"{noun}链接不能为空")
            if len(href) > NAVBAR_HREF_MAX:
                raise ValidationError(f"{noun}链接过长")
            if not _NAV_HREF_RE.fullmatch(href):
                raise ValidationError(f"{noun}链接必须以 / 开头（站内路径）或 http(s):// 开头")
            out.append({"label": label, "href": href})
        return out

    def _clean_navbar_items(self, items) -> list[dict]:
        return self._clean_link_items(items, max_items=NAVBAR_MAX_ITEMS,
                                      max_label=NAVBAR_LABEL_MAX, noun="导航")

    def _clean_toolbar_items(self, items) -> list[dict]:
        return self._clean_link_items(items, max_items=TOOLBAR_MAX_ITEMS,
                                      max_label=TOOLBAR_LABEL_MAX, noun="快捷按钮")

    def _get_setting_json(self, key: str, default_items) -> list[dict]:
        with self._lock:
            row = self._conn().execute(
                "SELECT value FROM site_settings WHERE key=?", (key,)).fetchone()
        if row is None:
            return [dict(x) for x in default_items]
        try:
            raw = json.loads(row["value"])
            return self._clean_navbar_items(raw) if key == "navbar_items" else self._clean_toolbar_items(raw)
        except (ValueError, TypeError) as exc:  # 损坏的配置回退默认
            logger.warning("%s 配置损坏，回退默认: %s", key, exc)
            return [dict(x) for x in default_items]

    def _save_setting_json(self, key: str, cleaned: list[dict]) -> list[dict]:
        now = _now_ms()
        with self._write_tx() as con:
            con.execute(
                "INSERT INTO site_settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key, json.dumps(cleaned, ensure_ascii=False), now))
        return cleaned

    def get_navbar_items(self) -> list[dict]:
        """顶部导航栏项目；未配置时返回默认「清单」。"""
        return self._get_setting_json("navbar_items", NAVBAR_DEFAULT_ITEMS)

    def save_navbar_items(self, items) -> list[dict]:
        """保存导航栏项目（整体替换）；返回规范化后的列表。"""
        return self._save_setting_json("navbar_items", self._clean_navbar_items(items))

    def get_toolbar_buttons(self) -> list[dict]:
        """列表工具栏最左侧快捷按钮；未配置时返回默认「LTX破解」。"""
        return self._get_setting_json("toolbar_buttons", default_toolbar_items())

    def save_toolbar_buttons(self, items) -> list[dict]:
        """保存工具栏快捷按钮（整体替换）；返回规范化后的列表。"""
        return self._save_setting_json("toolbar_buttons", self._clean_toolbar_items(items))

    # ======================== 主题覆盖（site_settings.theme） ========================
    def get_theme_override(self) -> "dict | None":
        """设置页保存的主题覆盖 {preset, overrides}；未配置或损坏返回 None（跟随 config.toml）。"""
        with self._lock:
            row = self._conn().execute(
                "SELECT value FROM site_settings WHERE key='theme'").fetchone()
        if row is None:
            return None
        try:
            raw = json.loads(row["value"])
        except (ValueError, TypeError) as exc:
            logger.warning("theme 配置损坏，回退跟随 config.toml: %s", exc)
            return None
        return theme_config.clean_theme_override(raw)

    def save_theme_override(self, preset, overrides=None) -> dict:
        """保存主题覆盖（整体替换）；preset 不在预设表里时抛 ValidationError。"""
        preset_norm = str(preset or "").strip().lower()
        if preset_norm not in theme_config.THEME_PRESETS:
            raise ValidationError("主题预设不存在")
        clean = theme_config.clean_theme_override(
            {"preset": preset_norm, "overrides": overrides if isinstance(overrides, dict) else {}})
        if clean is None:  # preset 已校验，正常不会走到这里
            raise ValidationError("主题配置不正确")
        now = _now_ms()
        with self._write_tx() as con:
            con.execute(
                "INSERT INTO site_settings (key, value, updated_at) VALUES ('theme', ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (json.dumps(clean, ensure_ascii=False), now))
        return clean

    def clear_theme_override(self) -> None:
        """清除主题覆盖，恢复跟随 config.toml [theme]。"""
        with self._write_tx() as con:
            con.execute("DELETE FROM site_settings WHERE key='theme'")

    # ======================== 影片标签覆盖（movie_tag_overrides） ========================
    def get_movie_tag_overrides(self, movie_id) -> dict:
        """某影片的用户标签覆盖：{add: [...], remove: [...], items: [{tag_id, tag_name, action}]}。"""
        mid = _valid_movie_id(movie_id)
        with self._lock:
            rows = self._conn().execute(
                "SELECT tag_id, tag_name, action FROM movie_tag_overrides "
                "WHERE movie_id=? ORDER BY tag_id", (mid,)).fetchall()
        out: dict = {"add": [], "remove": [], "items": []}
        for r in rows:
            if r["action"] in ("add", "remove"):
                out[r["action"]].append(r["tag_id"])
                out["items"].append({
                    "tag_id": r["tag_id"],
                    "tag_name": r["tag_name"] or "",
                    "action": r["action"],
                })
        return out

    def all_movie_tag_overrides(self) -> "list[dict]":
        """读取用户库全部标签覆盖（供只读快照构建与迁移前规范化使用；从不写入主库）。"""
        with self._lock:
            rows = self._conn().execute(
                "SELECT movie_id, tag_id, tag_name, action FROM movie_tag_overrides "
                "ORDER BY movie_id, tag_id").fetchall()
        return [{
            "movie_id": r["movie_id"],
            "tag_id": r["tag_id"],
            "tag_name": r["tag_name"] or "",
            "action": r["action"],
        } for r in rows]

    def apply_movie_tag_overrides(self, movie_id, add_ids=(), remove_ids=(), base_ids=(),
                                  tag_names=None) -> dict:
        """应用标签增删（以主库原始标签集合 base_ids 判断该写 add 还是 remove 覆盖）。

        - add_ids：用户想添加的标签；原始已有 → 删除 remove 覆盖；原始没有 → 写 add 覆盖
        - remove_ids：用户想删除的标签；原始已有 → 写 remove 覆盖；原始没有 → 删除 add 覆盖
        - tag_names：{tag_id: name}，随覆盖记录保存标签名（主库重建后按名解析新 tag_id）
        """
        mid = _valid_movie_id(movie_id)
        base = {str(x) for x in (base_ids or ())}
        adds = [_valid_tag_id(x) for x in (add_ids or ())]
        removes = [_valid_tag_id(x) for x in (remove_ids or ())]
        names = tag_names or {}
        now = _now_ms()
        with self._write_tx() as con:
            for tid in adds:
                if tid in base:
                    con.execute(
                        "DELETE FROM movie_tag_overrides WHERE movie_id=? AND tag_id=?",
                        (mid, tid))
                else:
                    con.execute(
                        "INSERT INTO movie_tag_overrides "
                        "(movie_id, tag_id, tag_name, action, created_at, updated_at) "
                        "VALUES (?,?,?, 'add', ?, ?) "
                        "ON CONFLICT(movie_id, tag_id) DO UPDATE SET "
                        "tag_name=excluded.tag_name, action='add', updated_at=excluded.updated_at",
                        (mid, tid, str(names.get(tid) or ""), now, now))
            for tid in removes:
                if tid in base:
                    con.execute(
                        "INSERT INTO movie_tag_overrides "
                        "(movie_id, tag_id, tag_name, action, created_at, updated_at) "
                        "VALUES (?,?,?, 'remove', ?, ?) "
                        "ON CONFLICT(movie_id, tag_id) DO UPDATE SET "
                        "tag_name=excluded.tag_name, action='remove', updated_at=excluded.updated_at",
                        (mid, tid, str(names.get(tid) or ""), now, now))
                else:
                    con.execute(
                        "DELETE FROM movie_tag_overrides WHERE movie_id=? AND tag_id=?",
                        (mid, tid))
        return self.get_movie_tag_overrides(mid)

    @staticmethod
    def _rewrite_rows_tx(con, mid: str, entries, now: int) -> None:
        """在已开启的事务内重写某影片的覆盖记录。"""
        con.execute("DELETE FROM movie_tag_overrides WHERE movie_id=?", (mid,))
        seen = {}
        for tid, tname, action in entries:
            tid = _valid_tag_id(tid)
            if action in ("add", "remove"):
                # 同一 tag_id 只保留一条（PK 约束），按后写入优先
                seen[tid] = (mid, tid, str(tname or ""), action, now, now)
        for row in seen.values():
            con.execute(
                "INSERT INTO movie_tag_overrides "
                "(movie_id, tag_id, tag_name, action, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?)", row)

    def rewrite_movie_tag_overrides(self, movie_id, entries) -> None:
        """单事务重写某影片的覆盖记录为 (tag_id, tag_name, action) 列表（内部迁移用）。"""
        mid = _valid_movie_id(movie_id)
        now = _now_ms()
        with self._write_tx() as con:
            self._rewrite_rows_tx(con, mid, entries, now)

    def rewrite_many_movie_tag_overrides(self, entries_by_movie: dict) -> None:
        """单事务批量重写多部影片的覆盖记录（任一失败整体回滚）。"""
        if not entries_by_movie:
            with self._lock:
                self._write_seq += 1
            return
        clean: dict = {}
        for movie_id, entries in entries_by_movie.items():
            clean[_valid_movie_id(movie_id)] = list(entries or ())
        now = _now_ms()
        with self._write_tx() as con:
            for mid, entries in clean.items():
                self._rewrite_rows_tx(con, mid, entries, now)

    def reset_movie_tag_overrides(self, movie_id) -> dict:
        """清空某影片的全部标签覆盖，恢复主库原始标签。"""
        mid = _valid_movie_id(movie_id)
        with self._write_tx() as con:
            con.execute("DELETE FROM movie_tag_overrides WHERE movie_id=?", (mid,))
        return self.get_movie_tag_overrides(mid)
