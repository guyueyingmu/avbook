"""
解析阶段：爬虫源库原始 JSON → javdb_parsed.db + raw_tags 旁路库（与 taxonomy 无关）。
"""
from __future__ import annotations
import json
import os
import sqlite3
import time
from pathlib import Path
from avbook import taxonomy
from .ddl import BATCH, CORE_DDL, CORE_INDEX_SQL, MOVIE_INSERT_SQL, MOVIE_SELECT_SQL, PAGE_SIZE, RAW_TAG_DDL, SCHEMA_VERSION
from avbook.preview import compact_preview_rows
from .util import _RawTagWriter, _backfill_magnets_counts, _backfill_magnets_latest, _bool_int, _clean_id, _decode_json, _float_or_none, _flush, _int_or_none, _new_stats, _sqlite_uri, _table_cols, _table_exists, _text

_SQL_MTAGS = "INSERT INTO movie_tags (movie_id, tag_id) VALUES (?, ?)"
_SQL_MACTORS = "INSERT INTO movie_actors (movie_id, actor_id, seq) VALUES (?, ?, ?)"
_SQL_PREV = "INSERT INTO preview_images (movie_id, seq, url) VALUES (?, ?, ?)"
_SQL_PLAY = "INSERT INTO play_sources (movie_id, sid, name) VALUES (?, ?, ?)"
_SQL_REL = "INSERT INTO related_movies (movie_id, kind, seq, rel_id) VALUES (?, ?, ?, ?)"


def _parse_updated_at(detail_fetched_at, magnets_fetched_at, list_seen_at, pv_fetched_at):
    """源库多个抓取时间戳取最大作为 movies.updated_at（无有效值返回 None）。"""
    updated_at = (detail_fetched_at
                  if isinstance(detail_fetched_at, (int, float)) and detail_fetched_at
                  else None)
    for v in (magnets_fetched_at, list_seen_at, pv_fetched_at):
        if isinstance(v, (int, float)) and v and (updated_at is None or v > updated_at):
            updated_at = v
    return int(updated_at) if updated_at is not None else None


def _build_movie_row(row, entities: "dict[tuple[str, str], str]") -> tuple:
    """源库一行 → (movies 插入元组, mid, mtype_int, detail_z)，并顺带收集实体名称。"""
    (mid, number, number_letter, title, origin_title, summary, cover_url, thumb_url,
     duration, release_date, score, mtype, want, watched, reviews, comments,
     magnets_count, has_cnsub, has_preview_video, has_preview_images, can_play,
     play_subtitle, maker_id, maker_name, publisher_id, publisher_name, series_id,
     series_name, director_id, director_name, preview_video_url,
     pv_fetched_at, detail_fetched_at, magnets_fetched_at, list_seen_at,
     detail_z) = row

    # ---- 标量字段（源 movies 列与 detail_z 标量一致；无详情行已由列表列兜底） ----
    release_date = _text(release_date)
    if release_date is not None:
        release_date = release_date.strip() or None
    mtype_int = _int_or_none(mtype)
    if mtype_int is None:
        mtype_int = 0
    updated_at = _parse_updated_at(detail_fetched_at, magnets_fetched_at, list_seen_at, pv_fetched_at)

    mid_maker = _clean_id(maker_id)
    mid_pub = _clean_id(publisher_id)
    mid_series = _clean_id(series_id)
    mid_director = _clean_id(director_id)
    if mid_maker and maker_name:
        entities[("maker", mid_maker)] = str(maker_name)
    if mid_pub and publisher_name:
        entities[("publisher", mid_pub)] = str(publisher_name)
    if mid_series and series_name:
        entities[("series", mid_series)] = str(series_name)
    if mid_director and director_name:
        entities[("director", mid_director)] = str(director_name)

    movie = (
        mid,
        str(number) if number is not None else "",
        _text(number_letter),
        _text(title),
        _text(origin_title),
        _text(summary),
        _text(cover_url),
        _text(thumb_url),
        _int_or_none(duration),
        release_date,
        _float_or_none(score),
        mtype_int,
        _int_or_none(want) or 0,
        _int_or_none(watched) or 0,
        _int_or_none(reviews) or 0,
        _int_or_none(comments) or 0,
        _int_or_none(magnets_count) or 0,
        _bool_int(has_cnsub),
        _bool_int(has_preview_video),
        _bool_int(has_preview_images),
        _bool_int(can_play),
        _bool_int(play_subtitle),
        _text(preview_video_url),
        mid_maker, mid_pub, mid_series, mid_director,
        updated_at,
    )
    return movie, mid, mtype_int, detail_z


def _collect_raw_tags(raw_writer, mid: str, t_int: int, tags: list) -> None:
    """解析阶段：只落原始 (id, name) 对，归一留到物化阶段（改 taxonomy 无需重解析）。"""
    raw_pairs: list = []
    seen_raw = set()
    for t in tags:
        if not isinstance(t, dict):
            continue
        raw_id = t.get("id")
        rid = None if raw_id is None else str(raw_id).strip() or None
        nm = t.get("name")
        nm = "" if nm is None else str(nm).strip()
        if not rid and not nm:
            continue
        key = (rid, nm)
        if key in seen_raw:
            continue
        seen_raw.add(key)
        raw_pairs.append([rid, nm])
    raw_writer.add(mid, t_int, raw_pairs)


def _collect_tags(mid: str, t_int: int, tags: list, *, conn, buf_mtags: list, stats: dict,
                  tc: dict, fixed_names, name_votes, alias_votes) -> None:
    """物化/增量阶段：把 detail JSON 的 tags 归一为 tag_id 并写入 movie_tags 缓冲。

    tag_id = 't{type}:{目标站标签 id}'（无原始 id 的本地标签回退 't{type}:{规范名}'）。
    同一 (type, id) 多个 name 时：面板项规范名优先（以 panel 为准），否则按归一后名称的众数。
    """
    tag_id_of = taxonomy.tag_id
    canonical = taxonomy.canonical
    panel_tag_by_value = taxonomy.panel_tag_by_value
    seen_tags = set()
    for t in tags:
        if not isinstance(t, dict):
            continue
        nm = t.get("name")
        nm = "" if nm is None else str(nm).strip()
        raw_id = t.get("id")
        rid = None if raw_id is None else str(raw_id).strip() or None
        if not rid and not nm:
            continue
        if rid:
            tid = tag_id_of(t_int, rid)
            if fixed_names is not None:
                pn = panel_tag_by_value(t_int, rid)
                if pn:
                    fixed_names[tid] = pn
                elif nm and name_votes is not None:
                    canon = canonical(t_int, nm)
                    votes = name_votes.setdefault(tid, {})
                    votes[canon] = votes.get(canon, 0) + 1
        else:
            canon = canonical(t_int, nm)
            tid = tag_id_of(t_int, canon)
            if fixed_names is not None:
                fixed_names.setdefault(tid, canon)
        if alias_votes is not None and nm:
            av = alias_votes.setdefault((t_int, nm), {})
            av[tid] = av.get(tid, 0) + 1
        if tid in seen_tags:
            continue
        seen_tags.add(tid)
        buf_mtags.append((mid, tid))
        tc[tid] = tc.get(tid, 0) + 1
        stats["movie_tags"] += 1
        if len(buf_mtags) >= BATCH:
            _flush(conn, buf_mtags, _SQL_MTAGS)


def _collect_actors(mid: str, actors: list, *, conn, buf_mactors: list, stats: dict,
                    actors_map: dict) -> None:
    int_or_none = _int_or_none
    seen_actors = set()
    for seq, a in enumerate(actors):
        if not isinstance(a, dict):
            continue
        aid = a.get("id")
        if aid is None:
            continue
        aid = str(aid).strip()
        if not aid or aid in seen_actors:
            continue
        seen_actors.add(aid)
        buf_mactors.append((mid, aid, seq))
        stats["movie_actors"] += 1
        aname = a.get("name")
        agender = a.get("gender")
        aavatar = a.get("avatar_url")
        cur_a = actors_map.get(aid)
        if cur_a is None:
            actors_map[aid] = [
                str(aname) if aname is not None else None,
                int_or_none(agender),
                str(aavatar) if aavatar else None,
            ]
        else:
            if aname:
                cur_a[0] = str(aname)
            if agender is not None:
                cur_a[1] = int_or_none(agender)
            if aavatar:
                cur_a[2] = str(aavatar)
        if len(buf_mactors) >= BATCH:
            _flush(conn, buf_mactors, _SQL_MACTORS)


def _collect_previews(mid: str, imgs: list, *, conn, buf_prev: list, stats: dict) -> None:
    """预览图（存 large_url，缺失回退 thumb_url）；可推导影片只落 seq 最大一行。"""
    prev_rows = []
    for i, it in enumerate(imgs):
        if not isinstance(it, dict):
            continue
        u = it.get("large_url") or it.get("thumb_url")
        if u:
            prev_rows.append((i, str(u)))
    for seq, u in compact_preview_rows(prev_rows):
        buf_prev.append((mid, seq, u))
        stats["preview_images"] += 1
        if len(buf_prev) >= BATCH:
            _flush(conn, buf_prev, _SQL_PREV)


def _collect_play_sources(mid: str, ps: list, *, conn, buf_play: list, stats: dict) -> None:
    seen_sid = set()
    for it in ps:
        if not isinstance(it, dict):
            continue
        sid = it.get("id")
        if sid is None:
            continue
        sid = str(sid).strip()
        if not sid or sid in seen_sid:
            continue
        seen_sid.add(sid)
        pname = it.get("name")
        buf_play.append((mid, sid, str(pname) if pname is not None else None))
        stats["play_sources"] += 1
        if len(buf_play) >= BATCH:
            _flush(conn, buf_play, _SQL_PLAY)


def _collect_related(d: dict, mid: str, *, conn, buf_rel: list, stats: dict) -> None:
    """相关推荐（保留接口顺序 seq）。"""
    for rel_kind, rel_field in (("actor", "actor_movies"), ("relative", "relative_movies")):
        arr = d.get(rel_field)
        if not isinstance(arr, list):
            continue
        seen_rel = set()
        seq = 0
        for it in arr:
            if not isinstance(it, dict):
                continue
            rid = it.get("id")
            if rid is None:
                continue
            rid = str(rid).strip()
            if not rid or rid in seen_rel:
                continue
            seen_rel.add(rid)
            buf_rel.append((mid, rel_kind, seq, rid))
            stats["related_movies"] += 1
            seq += 1
            if len(buf_rel) >= BATCH:
                _flush(conn, buf_rel, _SQL_REL)


def _import_movies(conn: sqlite3.Connection, stats: dict, quiet: bool,
                   tag_counts: "dict | None" = None, *,
                   raw_writer: "_RawTagWriter | None" = None,
                   changed: bool = False,
                   name_votes: "dict | None" = None,
                   fixed_names: "dict | None" = None,
                   alias_votes: "dict | None" = None) -> None:
    """遍历源 movies + movie_raw，写 movies 及标签/演员/实体/预览图/播放源/相关影片。

    raw_writer：解析阶段传入——只把原始 tags 写入旁路库，不写 movie_tags（留给物化阶段）；
    tag_counts：非解析阶段（增量 / 旧路径）用于累计 movie_tags 计数；
    changed：增量模式——仅处理 temp.changed 里的影片；
    name_votes/fixed_names/alias_votes：增量模式收集新标签的名称与原始名映射。
    """
    t0 = time.time()
    tc: dict = tag_counts if tag_counts is not None else {}
    actors_map: dict[str, list] = {}
    entities: dict[tuple[str, str], str] = {}

    buf_movies: list[tuple] = []
    buf_mtags: list[tuple] = []
    buf_mactors: list[tuple] = []
    buf_prev: list[tuple] = []
    buf_play: list[tuple] = []
    buf_rel: list[tuple] = []

    movie_sql = MOVIE_SELECT_SQL
    if changed:
        movie_sql += " JOIN temp.changed c ON c.id = m.id"
    for row in conn.execute(movie_sql):
        movie_row, mid, mtype_int, detail_z = _build_movie_row(row, entities)
        buf_movies.append(movie_row)
        stats["movies"] += 1
        if len(buf_movies) >= BATCH:
            _flush(conn, buf_movies, MOVIE_INSERT_SQL)

        # ---- 子表：仅 detail_z 可解析时写入 ----
        if detail_z is None:
            stats["missing_detail"] += 1
            continue
        d = _decode_json(detail_z)
        if d is None:
            stats["bad_json"] += 1
            continue

        tags = d.get("tags")
        if isinstance(tags, list):
            if raw_writer is not None:
                _collect_raw_tags(raw_writer, mid, mtype_int, tags)
            else:
                _collect_tags(mid, mtype_int, tags, conn=conn, buf_mtags=buf_mtags, stats=stats,
                              tc=tc, fixed_names=fixed_names, name_votes=name_votes,
                              alias_votes=alias_votes)

        actors = d.get("actors")
        if isinstance(actors, list):
            _collect_actors(mid, actors, conn=conn, buf_mactors=buf_mactors, stats=stats,
                            actors_map=actors_map)

        imgs = d.get("preview_images")
        if isinstance(imgs, list):
            _collect_previews(mid, imgs, conn=conn, buf_prev=buf_prev, stats=stats)

        ps = d.get("play_sources")
        if isinstance(ps, list):
            _collect_play_sources(mid, ps, conn=conn, buf_play=buf_play, stats=stats)

        _collect_related(d, mid, conn=conn, buf_rel=buf_rel, stats=stats)

    _flush(conn, buf_movies, MOVIE_INSERT_SQL)
    _flush(conn, buf_mtags, _SQL_MTAGS)
    _flush(conn, buf_mactors, _SQL_MACTORS)
    _flush(conn, buf_prev, _SQL_PREV)
    _flush(conn, buf_play, _SQL_PLAY)
    _flush(conn, buf_rel, _SQL_REL)

    # 字典表（tags 在用户覆盖重放后统一写入，见 _insert_tags）
    # OR REPLACE：增量构建时允许覆盖已存在行
    conn.executemany(
        "INSERT OR REPLACE INTO actors (actor_id, name, gender, avatar_url) VALUES (?, ?, ?, ?)",
        [(aid, v[0], v[1], v[2]) for aid, v in actors_map.items()])
    conn.executemany(
        "INSERT OR REPLACE INTO entities (kind, entity_id, name) VALUES (?, ?, ?)",
        [(k[0], k[1], nm) for k, nm in entities.items()])
    stats["actors"] = len(actors_map)
    stats["entities"] = len(entities)
    if not quiet:
        print(f"  {'movies':16s} {stats['movies']:9d} 行  {time.time() - t0:6.1f}s")


def _import_magnets_app(conn: sqlite3.Connection, stats: dict, quiet: bool,
                        changed: bool = False) -> None:
    """解压 src.magnets.raw_z 导入 magnets（source='app'）。changed=True 时只导 temp.changed 里的影片。"""
    t0 = time.time()
    src_cols = set(_table_cols(conn, "src", "magnets"))
    raw_col = "g.raw_z" if "raw_z" in src_cols else "NULL"
    join_sql = " JOIN temp.changed c ON c.id = g.movie_id" if changed else ""
    sql = (
        "SELECT g.movie_id, g.seq, g.name, g.hash, g.size, g.cnsub, g.hd, g.files_count, "
        f"g.created_at, {raw_col} "
        f"FROM src.magnets g{join_sql} ORDER BY g.movie_id, g.seq")
    insert_sql = (
        "INSERT INTO magnets (movie_id, seq, type, name, hash, size, cnsub, hd, "
        "files_count, created_at, url, pikpak_url, tags_json, locked, source) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
    buf: list[tuple] = []
    total = 0
    for row in conn.execute(sql):
        (movie_id, seq, name_c, hash_c, size_c, cnsub_c, hd_c, files_c, created_c, raw_z) = row
        raw = _decode_json(raw_z) if raw_z else None
        if raw:
            rtype = raw.get("type")
            itype = str(rtype).lower() if rtype else "magnet"
            if itype not in ("magnet", "ed2k"):
                itype = "magnet"
            name = raw.get("name") if raw.get("name") is not None else name_c
            hash_ = raw.get("hash") if raw.get("hash") is not None else hash_c
            size = raw.get("size") if raw.get("size") is not None else size_c
            cnsub = raw.get("cnsub") if raw.get("cnsub") is not None else cnsub_c
            hd = raw.get("hd") if raw.get("hd") is not None else hd_c
            files_count = (raw.get("files_count") if raw.get("files_count") is not None
                           else files_c)
            created_at = (raw.get("created_at") if raw.get("created_at") is not None
                          else created_c)
            url = raw.get("url") or None
            pikpak = raw.get("pikpak_url") or None
            tags = raw.get("tags") or []
            if not isinstance(tags, list):
                tags = []
        else:
            itype = "magnet"
            name, hash_, size = name_c, hash_c, size_c
            cnsub, hd, files_count, created_at = cnsub_c, hd_c, files_c, created_c
            url, pikpak, tags = None, None, []
        if itype != "ed2k":
            # 展示站不使用源库 magnet 的 url：统一置空，由展示层按 hash 派生磁链
            url = None
        # 展示站不使用 pikpak_url：无论 magnet / ed2k 一律置空
        pikpak = None
        tags_json = (json.dumps(tags, ensure_ascii=False, separators=(",", ":"))
                     if tags else "[]")
        buf.append((
            movie_id, seq, itype, _text(name), _text(hash_), _int_or_none(size),
            _bool_int(cnsub), _bool_int(hd), _int_or_none(files_count),
            _text(created_at), _text(url), _text(pikpak), tags_json, 0, "app",
        ))
        total += 1
        if len(buf) >= BATCH:
            conn.executemany(insert_sql, buf)
            buf.clear()
    if buf:
        conn.executemany(insert_sql, buf)
        buf.clear()
    stats["magnet_app"] = total
    if not quiet:
        print(f"  {'magnets(app)':16s} {total:9d} 行  {time.time() - t0:6.1f}s")


def _import_magnets_web(conn: sqlite3.Connection, stats: dict, quiet: bool,
                        changed: bool = False) -> None:
    """web_ed2k 仅对没有 app 磁力的影片导入（source='web'）。changed=True 时只导 temp.changed 里的影片。"""
    t0 = time.time()
    if not _table_exists(conn, "src", "web_ed2k"):
        stats["magnet_web"] = 0
        if not quiet:
            print(f"  {'magnets(web)':16s} {'(无 web_ed2k 表)':>9s}")
        return
    changed_filter = (" AND w.movie_id IN (SELECT id FROM temp.changed)"
                      if changed else "")
    before = conn.total_changes
    conn.execute(
        "INSERT INTO magnets (movie_id, seq, type, name, hash, size, cnsub, hd, "
        "files_count, created_at, url, pikpak_url, tags_json, locked, source) "
        "SELECT w.movie_id, w.seq, "
        "  CASE WHEN LOWER(COALESCE(w.type, '')) IN ('magnet', 'ed2k') "
        "       THEN LOWER(w.type) "
        "       WHEN COALESCE(w.locked, 0) <> 0 THEN 'ed2k' ELSE 'magnet' END, "
        "  w.name, w.hash, w.size, COALESCE(w.cnsub, 0), COALESCE(w.hd, 0), "
        "  w.files_count, w.created_at, "
        "  CASE WHEN LOWER(COALESCE(w.type, '')) = 'ed2k' THEN w.url ELSE NULL END, "
        "  NULL, "
        "  CASE WHEN w.tags IS NULL OR TRIM(w.tags) = '' THEN '[]' ELSE w.tags END, "
        "  COALESCE(w.locked, 0), 'web' "
        "FROM src.web_ed2k w "
        "WHERE NOT EXISTS (SELECT 1 FROM main.magnets m WHERE m.movie_id = w.movie_id)"
        + changed_filter)
    total = conn.total_changes - before
    stats["magnet_web"] = total
    if not quiet:
        print(f"  {'magnets(web)':16s} {total:9d} 行  {time.time() - t0:6.1f}s")


def parse_source(src: Path, parsed_db: Path, *, quiet: bool = False) -> dict:
    """解析阶段（重，与 taxonomy 无关）：爬虫主库 → javdb_parsed.db + .tags 旁路库。

    - javdb_parsed.db：核心表（movies/actors/movie_actors/entities/magnets/preview_images/
      play_sources/related_movies/meta）+ 核心索引，不含任何标签相关表；
    - javdb_parsed.db.tags：raw_tags(movie_id, type, tags) 每部影片一行原始 tags；
    - 两库通过 meta.raw_tags_built_at / meta.built_at 配对，物化阶段会校验。

    产物可被 materialize_from_parsed 反复复用：之后改 taxonomy 只需重跑物化阶段。
    """
    src = Path(src).expanduser().resolve()
    parsed_db = Path(parsed_db).expanduser().resolve()
    tag_db = parsed_db.with_name(parsed_db.name + ".tags")
    if not src.exists():
        raise SystemExit(f"找不到源数据库：{src}")
    parsed_db.parent.mkdir(parents=True, exist_ok=True)
    tmp = parsed_db.with_name(parsed_db.name + ".building")
    tmp_tags = tag_db.with_name(tag_db.name + ".building")
    for p in (tmp, tmp_tags):
        if p.exists():
            p.unlink()
    t_all = time.time()
    if not quiet:
        print(f"[解析] 源库: {src}（{src.stat().st_size / 1048576:.1f} MB）")
        print(f"[解析] 产出: {parsed_db.name} + {tag_db.name}")
    stats = _new_stats()
    built_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    conn = None
    tconn = None
    writer = None
    ok = False
    try:
        # 标签旁路库（raw_tags）
        tconn = sqlite3.connect(_sqlite_uri(tmp_tags, "rwc"), uri=True,
                                timeout=60, isolation_level=None)
        tconn.execute(f"PRAGMA page_size={PAGE_SIZE}")
        tconn.execute("PRAGMA journal_mode=OFF")
        tconn.execute("PRAGMA synchronous=OFF")
        tconn.execute("PRAGMA temp_store=MEMORY")
        tconn.execute("PRAGMA cache_size=-131072")
        for ddl in RAW_TAG_DDL:
            tconn.execute(ddl)
        writer = _RawTagWriter(tconn)

        conn = sqlite3.connect(_sqlite_uri(tmp, "rwc"), uri=True,
                               timeout=60, isolation_level=None)
        conn.execute(f"PRAGMA page_size={PAGE_SIZE}")
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-262144")
        uri = _sqlite_uri(src, "ro").replace("'", "''")
        # 离线构建专用：只读 ATTACH 源库（运行期服务绝不 ATTACH）
        conn.execute(f"ATTACH DATABASE '{uri}' AS src")
        for required in ("movies", "movie_raw", "magnets"):
            if not _table_exists(conn, "src", required):
                raise SystemExit(f"源库缺少表 {required}，不是爬虫主库？")
        for ddl in CORE_DDL:
            conn.execute(ddl)
        conn.execute("BEGIN")
        try:
            _import_movies(conn, stats, quiet, None, raw_writer=writer)
            writer.flush()
            _import_magnets_app(conn, stats, quiet)
            _import_magnets_web(conn, stats, quiet)
            _backfill_magnets_latest(conn, quiet=quiet)
            stats["magnet_count_fixed"] = _backfill_magnets_counts(conn, quiet=quiet)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

        # 核心索引（单事务）
        t0 = time.time()
        conn.execute("BEGIN")
        try:
            for sql in CORE_INDEX_SQL:
                conn.execute(sql)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        if not quiet:
            print(f"  {'core indexes':16s} {len(CORE_INDEX_SQL):9d} 个  {time.time() - t0:6.1f}s")

        conn.execute("DETACH DATABASE src")
        conn.close()
        conn = None

        # parsed meta + ANALYZE + integrity_check
        meta_conn = sqlite3.connect(str(tmp), timeout=60, isolation_level=None)
        meta_conn.execute("PRAGMA journal_mode=DELETE")
        meta_conn.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", [
            ("schema_version", SCHEMA_VERSION),
            ("parsed_at", built_at),
            ("source_db", str(src)),
            ("movie_count", str(stats["movies"])),
            ("missing_detail_count", str(stats["missing_detail"])),
            ("bad_json_count", str(stats["bad_json"])),
            ("actor_count", str(stats["actors"])),
            ("movie_actor_count", str(stats["movie_actors"])),
            ("entity_count", str(stats["entities"])),
            ("preview_image_count", str(stats["preview_images"])),
            ("play_source_count", str(stats["play_sources"])),
            ("related_count", str(stats["related_movies"])),
            ("magnet_app_count", str(stats["magnet_app"])),
            ("magnet_web_count", str(stats["magnet_web"])),
            ("raw_tags_built_at", built_at),
            ("raw_tags_movies", str(writer.total)),
        ])
        t0 = time.time()
        meta_conn.execute("ANALYZE")
        meta_conn.execute("PRAGMA optimize")
        check = meta_conn.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise SystemExit(f"parsed 库 integrity_check 失败：{check}")
        meta_conn.close()
        if not quiet:
            print(f"  {'analyze':16s} {'':9s}     {time.time() - t0:6.1f}s")

        # 旁路库收尾
        tconn.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", [
            ("built_at", built_at),
            ("raw_tags_movies", str(writer.total)),
        ])
        tconn.execute("ANALYZE")
        check_t = tconn.execute("PRAGMA integrity_check").fetchone()[0]
        if check_t != "ok":
            raise SystemExit(f"raw_tags 库 integrity_check 失败：{check_t}")
        tconn.close()
        tconn = None

        # 原子替换：先旁路库再 parsed（parsed meta 的 raw_tags_built_at 负责配对校验）
        os.replace(tmp_tags, tag_db)
        os.replace(tmp, parsed_db)
        ok = True
        stats["raw_tags_movies"] = writer.total
        if not quiet:
            print(f"[解析] 完成: {parsed_db.name}（{parsed_db.stat().st_size / 1048576:.1f} MB）"
                  f" + {tag_db.name}（{tag_db.stat().st_size / 1048576:.1f} MB），"
                  f"耗时 {time.time() - t_all:.1f}s；raw_tags {writer.total} 部")
        return {"parsed_db": str(parsed_db), "tag_db": str(tag_db),
                "raw_tags_movies": writer.total, "tables": stats}
    finally:
        for c in (conn, tconn):
            if c is not None:
                try:
                    c.close()
                except sqlite3.Error:
                    pass
        if not ok:
            for p in (tmp, tmp_tags):
                if p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
