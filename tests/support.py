#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测试共享支撑：富夹具数据库构建、临时库隔离、本地 HTTP 测试服务。

供 Golden 快照测试与后续拆分后的各测试模块复用。
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from avbook import filtering, taxonomy  # noqa: E402
from avbook.filtering import FilterSpec  # noqa: E402
from avbook.app import AppContext  # noqa: E402
from avbook.config import Settings  # noqa: E402


def make_spec(repo, args, kind=None, base=None) -> FilterSpec:
    """测试辅助：由原始查询参数 dict 解析出 FilterSpec（列表值先归一为逗号分隔字符串）。"""
    if isinstance(args, FilterSpec):
        return args
    norm = {}
    for k, v in dict(args or {}).items():
        if isinstance(v, (list, tuple)):
            norm[k] = ",".join(str(x) for x in v)
        else:
            norm[k] = v
    spec, _ = filtering.parse_filter_spec(
        norm, kind=kind, base=base, tag_resolver=repo.catalog())
    return spec


def apply_schema(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        con.executescript((ROOT / "avbook" / "schema.sql").read_text(encoding="utf-8"))
        con.commit()
    finally:
        con.close()


def build_rich_fixture_db(path: Path, per_type: int = 36) -> None:
    """构建确定性富夹具库：5 个类别、覆盖标签交集/别名/概念/年份/时长/排序/分页/演员/实体。"""
    apply_schema(path)
    con = sqlite3.connect(str(path))
    try:
        tag_rows = {}
        panel_rows = []
        concept_rows = {}
        concept_tag_rows = set()
        alias_rows = []
        for t in range(5):
            panel_rows_t = 0
            for param, value, label, tag_name in taxonomy.tag_items(t):
                # 每个 tag 参数最多取前 10 个，保证各维度均有充足交集样本
                cat_items = [x for c in taxonomy.panel(t)["categories"] if c["param"] == param
                             for x in c["items"] if c["kind"] == "tag"]
                idx_in_cat = [str(x["value"]) for x in cat_items].index(str(value))
                if idx_in_cat >= 10:
                    continue
                tid = f"t{t}:{value}"
                tag_rows[tid] = (tid, t, tag_name, 0)  # movie_count 稍后重算
                panel_rows.append((t, param, str(value), label, tid, panel_rows_t))
                panel_rows_t += 1
                cid = taxonomy.concept_of(t, tag_name)
                concept_rows[cid] = cid
                concept_tag_rows.add((cid, tid))
            # 补充概念桥的显式跨类型映射（如 颜射/偷窥 等）
            for cid, mp in taxonomy.CONCEPTS.items():
                if t in mp:
                    for tid_key, t_row in list(tag_rows.items()):
                        if t_row[1] == t and t_row[2] == mp[t]:
                            concept_tag_rows.add((cid, tid_key))
                            concept_rows[cid] = cid
            # 别名样例（来自真实 taxonomy.ALIASES）
            for raw, canon in list((taxonomy.ALIASES.get(t) or {}).items())[:20]:
                # 找一个名字等于 canon 的 tag_id
                target = next((tid for tid, r in tag_rows.items()
                               if r[1] == t and r[2] == canon), None)
                if target and raw != canon:
                    alias_rows.append((t, raw, target))

        con.executemany(
            "INSERT INTO tags (tag_id, type, name, movie_count) VALUES (?, ?, ?, ?)",
            list(tag_rows.values()))
        con.executemany(
            "INSERT INTO panel_items (type, param, value, label, tag_id, sort) VALUES (?, ?, ?, ?, ?, ?)",
            panel_rows)
        con.executemany("INSERT INTO concepts (concept_id, name) VALUES (?, ?)",
                        list(concept_rows.items()))
        con.executemany("INSERT INTO concept_tags (concept_id, tag_id) VALUES (?, ?)",
                        sorted(concept_tag_rows))
        con.executemany("INSERT INTO tag_aliases (type, raw_name, tag_id) VALUES (?, ?, ?)",
                        alias_rows)

        # 实体与演员
        entities = []
        for i in range(1, 7):
            for kind in ("maker", "series", "director", "publisher"):
                entities.append((kind, f"{kind[:2]}{i:02d}", f"{kind}名{i:02d}"))
        con.executemany("INSERT INTO entities (kind, entity_id, name) VALUES (?, ?, ?)", entities)

        actors = [(f"act{i:02d}", f"演员{i:02d}", 0, "") for i in range(1, 13)]
        con.executemany("INSERT INTO actors (actor_id, name, gender, avatar_url) VALUES (?, ?, ?, ?)", actors)
        con.execute("INSERT INTO actors (actor_id, name, gender, avatar_url) VALUES ('shared1', '跨类演员', 0, '')")

        movies = []
        movie_tags = []
        movie_actors = []
        magnets = []
        # 每个类别按面板标签生成 tag_id 池（按维度分组，方便做确定性组合）
        cat_tids = {}
        for t in range(5):
            for c in taxonomy.panel(t)["categories"]:
                if c["kind"] != "tag":
                    continue
                tids = []
                for it in c["items"][:10]:
                    tid = f"t{t}:{it['value']}"
                    if tid in tag_rows:
                        tids.append(tid)
                if tids:
                    cat_tids[(t, c["param"])] = tids

        durations = [30, 60, 100, 150]
        years = ["2021-03-05", "2022-06-10", "2023-09-15", "2024-12-20", "2025-04-01", "2026-01-10"]
        params_by_type = {t: [k[1] for k in sorted(cat_tids) if k[0] == t] for t in range(5)}

        for t in range(5):
            params = params_by_type[t]
            for i in range(per_type):
                mid = f"m{t}{i:04d}"
                num = f"NUM{t}-{i:03d}"
                # 让不同类别在时间戳上有区分，分页时也能有稳定排序差异
                rel = years[(i + t) % len(years)]
                score = round(2.5 + ((i * 7 + t) % 50) / 10.0, 2)
                dur = durations[i % len(durations)]
                has_cnsub = 1 if i % 3 == 0 else 0
                can_play = 1 if i % 4 == 0 else 0
                mag_cnt = 2 if i % 5 != 0 else 0
                has_prev = 1 if i % 6 != 0 else 0
                mag_at = f"2026-{(i % 12) + 1:02d}-{(i % 27) + 1:02d}" if mag_cnt else None
                maker = f"ma{i % 6 + 1:02d}"
                publisher = f"pu{i % 6 + 1:02d}"
                series = f"se{i % 6 + 1:02d}"
                director = f"di{i % 6 + 1:02d}"
                movies.append((
                    mid, num, f"NUM{t}", f"测试标题 {num}", f"タイトル {num}", "", None, None, dur, rel, score,
                    t, i % 20, i % 15, i % 9, i % 7, mag_cnt, mag_at, has_cnsub, 0, has_prev,
                    can_play, 0, None, maker, publisher, series, director, 1700000000 + i))
                # 标签：隔行挂不同维度标签，保证单标签、多标签 AND 都有非空/可区分结果
                chosen = []
                for pi, param in enumerate(params):
                    pool = cat_tids[(t, param)]
                    if (i + pi) % 2 == 0:
                        chosen.append(pool[(i // 2 + pi) % len(pool)])
                if i % 9 == 0 and t == 0:
                    chosen.append("t0:390")  # LTX 标签（type 0 c7 value 390）
                for tid in set(chosen):
                    movie_tags.append((mid, tid))
                if i < 18:
                    movie_actors.append((mid, f"act{(i % 12) + 1:02d}", 0))
                    if i % 3 == 0:
                        movie_actors.append((mid, "shared1", 1))
                elif i % 3 == 0:
                    movie_actors.append((mid, "shared1", 0))
                if mag_cnt:
                    magnets.append((mid, 0, "magnet", f"Magnet {num}", f"hash{mid}", 2048,
                                    has_cnsub, 1 if i % 2 == 0 else 0, 1, mag_at or rel,
                                    "", None, "[]", 0, "app"))

        con.executemany(
            "INSERT INTO movies (id, number, number_letter, title, origin_title, summary, cover_url, thumb_url, "
            "duration, release_date, score, type, want_watch_count, watched_count, reviews_count, comments_count, "
            "magnets_count, magnets_latest_at, has_cnsub, has_preview_video, has_preview_images, can_play, "
            "play_subtitle, preview_video_url, maker_id, publisher_id, series_id, director_id, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            movies)
        con.executemany("INSERT INTO movie_tags (movie_id, tag_id) VALUES (?, ?)", movie_tags)
        con.executemany("INSERT INTO movie_actors (movie_id, actor_id, seq) VALUES (?, ?, ?)", movie_actors)
        con.executemany(
            "INSERT INTO magnets (movie_id, seq, type, name, hash, size, cnsub, hd, files_count, "
            "created_at, url, pikpak_url, tags_json, locked, source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            magnets)
        # 确保 t0:390 标签存在（即便上面循环中 value 390 不在前 10 个 tag_items 内）
        con.execute("INSERT OR IGNORE INTO tags (tag_id, type, name, movie_count) VALUES ('t0:390', 0, 'LTX破解', 0)")
        # 保证 t0:390 与单体作品概念关联
        con.execute("INSERT OR IGNORE INTO concepts (concept_id, name) VALUES ('LTX破解', 'LTX破解')")
        con.execute("INSERT OR IGNORE INTO concept_tags (concept_id, tag_id) VALUES ('LTX破解', 't0:390')")
        con.execute("INSERT OR IGNORE INTO concept_tags (concept_id, tag_id) VALUES ('单体作品', 't0:28')")
        con.execute("INSERT OR IGNORE INTO tags (tag_id, type, name, movie_count) VALUES ('t0:28', 0, '单体作品', 0)")

        # 同步冗余计数 movie_count
        con.execute("UPDATE tags SET movie_count = (SELECT COUNT(*) FROM movie_tags mt WHERE mt.tag_id = tags.tag_id)")
        con.commit()
    finally:
        con.close()


def make_empty_db(path: Path) -> None:
    apply_schema(path)


def make_fixture_db(path: Path) -> None:
    """最小 schema v3 主库：少量标签 / 面板项 / 概念 + 1 部影片，供页面渲染与查询测试使用。"""
    make_empty_db(path)
    con = sqlite3.connect(str(path))
    try:
        con.executemany(
            "INSERT INTO tags (tag_id, type, name, movie_count) VALUES (?, ?, ?, ?)",
            [
                ("t0:23", 0, "淫乱真实", 1),
                ("t0:145", 0, "偷窥", 1),
                ("t0:128", 0, "运动", 1),
                ("t0:57", 0, "美臀", 1),
                ("t0:46", 0, "颜射", 1),
                ("t0:17", 0, "巨乳", 1),
                ("t0:28", 0, "单体作品", 1),
                ("t1:8", 1, "顏射", 1),
                ("t1:138", 1, "偷窺", 1),
            ])
        con.executemany(
            "INSERT INTO panel_items (type, param, value, label, tag_id, sort) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [
                (0, "c1", "23", "淫亂真實", "t0:23", 0),
                (0, "c1", "145", "偷窺", "t0:145", 1),
                (0, "c1", "128", "運動", "t0:128", 2),
                (0, "c4", "57", "美臀", "t0:57", 3),
                (0, "c5", "46", "顏射", "t0:46", 4),
                (0, "c4", "17", "巨乳", "t0:17", 5),
                (0, "c7", "28", "單體作品", "t0:28", 6),
                (1, "c2", "8", "顏射", "t1:8", 0),
            ])
        con.execute("INSERT INTO concepts (concept_id, name) VALUES ('单体作品', '单体作品')")
        con.execute("INSERT INTO concept_tags (concept_id, tag_id) VALUES ('单体作品', 't0:28')")
        con.execute(
            "INSERT INTO movies (id, number, title, type, release_date, duration, score, "
            "magnets_count, has_cnsub, can_play, has_preview_images, has_preview_video) "
            "VALUES ('abc123', 'ABC-123', '测试影片', 0, '2025-01-01', 100, 4.5, 1, 1, 1, 1, 0)")
        con.execute("INSERT INTO movie_tags (movie_id, tag_id) VALUES ('abc123', 't0:23')")
        con.execute("INSERT INTO movie_tags (movie_id, tag_id) VALUES ('abc123', 't0:28')")
        con.commit()
    finally:
        con.close()


class TempDbCase(unittest.TestCase):
    """每个用例使用独立临时主库/用户库 AppContext 实例，互不污染全局状态。"""

    fixture = False

    def setUp(self):
        from avbook import app as app_mod
        self._old_fallback = app_mod.set_fallback_enabled(False)
        self.tmp = Path(tempfile.mkdtemp(prefix="avbook_test_"))
        self.db_path = self.tmp / "javdb.db"
        self.user_path = self.tmp / "javdb_user.db"
        if self.fixture:
            make_fixture_db(self.db_path)
        else:
            make_empty_db(self.db_path)
        self.app = AppContext(Settings.resolve(
            data_dir=self.tmp, db_path=self.db_path, user_db_path=self.user_path,
            img_cache_dir=self.tmp / "site_cache" / "img",
            config_path=self.tmp / "config.toml",
        ))
        self.repo = self.app.repo
        self.users = self.app.users
        self._use_app_cm = app_mod.use_app(self.app)
        self._use_app_cm.__enter__()

    def tearDown(self):
        from avbook import app as app_mod
        self._use_app_cm.__exit__(None, None, None)
        self.app.close()
        app_mod.set_fallback_enabled(self._old_fallback)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def view_ctx(self):
        from avbook.services import presenter
        return presenter.build_view_context(self.app)

    def actor_ctx(self, aid: str, mtype: int = 0, tvals=()):
        from avbook.views.context import ActorContextVM
        tvals = list(tvals)
        return ActorContextVM(
            label_counts=self.repo.actor_label_counts(aid, mtype),
            result_tag_counts=self.repo.actor_result_tag_counts(aid, tvals, mtype) if tvals else {},
            movie_count=self.repo.actor_movie_count(aid, mtype),
            type_counts=self.repo.actor_type_counts(aid),
        )


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


class HttpFixtureCase(unittest.TestCase):
    """每个用例独立临时主库/用户库，启动本地 HTTP 服务；测试只通过 HTTP 访问外部行为。"""

    fixture_builder = staticmethod(build_rich_fixture_db)
    init_user_db = False

    def setUp(self):
        from avbook import server
        from avbook import app as app_mod
        self._old_fallback = app_mod.set_fallback_enabled(False)
        self.server_mod = server
        self.tmp = Path(tempfile.mkdtemp(prefix="avbook_http_"))
        self.db_path = self.tmp / "javdb.db"
        self.user_path = self.tmp / "javdb_user.db"
        self.fixture_builder(self.db_path)
        self.app = AppContext(Settings.resolve(
            data_dir=self.tmp,
            db_path=self.db_path,
            user_db_path=self.user_path,
            img_cache_dir=self.tmp / "site_cache" / "img",
            config_path=self.tmp / "config.toml",
        ))
        self.repo = self.app.repo
        self.users = self.app.users
        self._use_app_cm = app_mod.use_app(self.app)
        self._use_app_cm.__enter__()
        if self.init_user_db:
            self.users.ensure_schema()
        self.httpd = server.Server(("127.0.0.1", 0), self.app)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self._old_log = server.Handler.log_message
        server.Handler.log_message = lambda self, *a, **k: None
        self._thread = threading.Thread(
            target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()

    def tearDown(self):
        from avbook import app as app_mod
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(timeout=5)
        self.server_mod.Handler.log_message = self._old_log
        self._use_app_cm.__exit__(None, None, None)
        self.app.close()
        app_mod.set_fallback_enabled(self._old_fallback)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def spec(self, args, kind=None, base=None) -> FilterSpec:
        return make_spec(self.repo, args, kind=kind, base=base)

    def request(self, path: str, cookie: str | None = None, method: str = "GET",
                json_body=None, follow: bool = True):
        headers = {}
        if cookie:
            headers["Cookie"] = cookie
        data = None
        if json_body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + urllib.parse.quote(path, safe="/?=&%,[]#'"), data=data, headers=headers, method=method)
        opener = urllib.request.build_opener() if follow else _NO_REDIRECT_OPENER
        try:
            resp = opener.open(req, timeout=15)
        except urllib.error.HTTPError as exc:
            body_bytes = exc.read()
            ct = exc.headers.get("Content-Type", "")
            return exc.code, exc.headers, body_bytes.decode("utf-8", "replace") if "text" in ct or "json" in ct else body_bytes
        body_bytes = resp.read()
        ct = resp.headers.get("Content-Type", "")
        return resp.status, resp.headers, body_bytes.decode("utf-8", "replace") if "text" in ct or "json" in ct else body_bytes


class TempPathsCase(unittest.TestCase):
    """独立临时主库/用户库 AppContext（仅建 schema，不建夹具），供不需要富夹具的集成测试继承。"""

    def setUp(self):
        from avbook import app as app_mod
        self._old_fallback = app_mod.set_fallback_enabled(False)
        self.tmp = Path(tempfile.mkdtemp(prefix="avbook_s5_"))
        self.db_path = self.tmp / "javdb.db"
        self.user_path = self.tmp / "javdb_user.db"
        apply_schema(self.db_path)
        self.app = AppContext(Settings.resolve(
            data_dir=self.tmp, db_path=self.db_path, user_db_path=self.user_path,
            img_cache_dir=self.tmp / "site_cache" / "img",
            config_path=self.tmp / "config.toml",
        ))
        self.repo = self.app.repo
        self.users = self.app.users
        self._use_app_cm = app_mod.use_app(self.app)
        self._use_app_cm.__enter__()

    def tearDown(self):
        from avbook import app as app_mod
        self._use_app_cm.__exit__(None, None, None)
        self.app.close()
        app_mod.set_fallback_enabled(self._old_fallback)
        shutil.rmtree(self.tmp, ignore_errors=True)
