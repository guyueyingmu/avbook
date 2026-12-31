"""
增量构建：基于现有主库只重解析变化影片（taxonomy 未变时）。
"""
from __future__ import annotations
import os
import shutil
import sqlite3
import time
from pathlib import Path
from avbook import taxonomy
from .ddl import COMPAT_INDEX_SQL, SCHEMA_VERSION
from avbook.preview import compact_preview_table
from .finalize import finalize_tag_tables, write_meta
from .overrides import pick_vote_name
from .parse import _import_magnets_app, _import_magnets_web, _import_movies
from .util import _backfill_magnets_counts, _backfill_magnets_latest, _ensure_magnets_latest_column, _new_stats, _resolve_user_db, _scrub_magnet_urls, _sqlite_uri, _table_exists, _taxonomy_digest


def _apply_changes(conn: sqlite3.Connection, stats: dict, meta: dict, cur_digest: str,
                   user_db, quiet: bool, changed_n: int, src: Path) -> None:
    """单事务重放变化/删除影片，重算标签相关表并写回 meta。"""
    conn.execute("BEGIN")
    try:
        # 旧标签显示名 / 别名（未变化影片的标签不在源库重读，沿用以保持稳定）
        old_names = {r[0]: r[1] for r in conn.execute(
            "SELECT tag_id, name FROM main.tags").fetchall()}
        old_aliases = {(int(r[0]), str(r[1])): r[2] for r in conn.execute(
            "SELECT type, raw_name, tag_id FROM main.tag_aliases").fetchall()}
        # 删除变化/删除影片的旧行
        ids_sql = "(SELECT id FROM changed UNION SELECT id FROM deleted)"
        for tbl in ("movie_tags", "movie_actors", "preview_images", "play_sources",
                    "related_movies", "magnets"):
            conn.execute(f"DELETE FROM main.{tbl} WHERE movie_id IN {ids_sql}")
        conn.execute(f"DELETE FROM main.movies WHERE id IN {ids_sql}")

        name_votes: dict[str, dict[str, int]] = {}
        fixed_names: dict[str, str] = {}
        alias_votes: dict[tuple[int, str], dict[str, int]] = {}
        if changed_n:
            _import_movies(conn, stats, quiet, {}, changed=True,
                           name_votes=name_votes, fixed_names=fixed_names,
                           alias_votes=alias_votes)
            _import_magnets_app(conn, stats, quiet, changed=True)
            _import_magnets_web(conn, stats, quiet, changed=True)
            _backfill_magnets_latest(conn, quiet=quiet, changed_only=True)
        # 磁力计数以 magnets 表实际行数为准（0→有 与 有→0/数量不符 都重算），每次增量全表兜底
        stats["magnet_count_fixed"] = _backfill_magnets_counts(conn, quiet=quiet)
        # 兼容旧库：magnet url / pikpak_url 清理；整表按混合方案压缩 preview_images
        _scrub_magnet_urls(conn, quiet=quiet)
        compact_preview_table(conn, quiet=quiet)

        # 精确重算 tag_counts（覆盖未变影片与已重放的旧覆盖），再幂等重放用户覆盖
        tag_counts = {tid: cnt for tid, cnt in conn.execute(
            "SELECT tag_id, COUNT(*) FROM main.movie_tags GROUP BY tag_id")}
        stats["movie_tags"] = sum(tag_counts.values())

        tag_names = dict(old_names)
        for tid, nm in fixed_names.items():
            tag_names[tid] = nm
        for tid, votes in name_votes.items():
            if tid not in tag_names and votes:
                tag_names[tid] = pick_vote_name(votes)
        for tid in tag_counts:
            if tid not in tag_names:
                parsed = taxonomy.parse_tag_id(tid)
                tag_names[tid] = parsed[1] if parsed else tid

        finalize_tag_tables(conn, user_db, stats, tag_counts, quiet=quiet,
                            tag_names=tag_names, alias_votes=alias_votes,
                            base_aliases=old_aliases, reset_existing=True)

        # 清理孤立字典行（已删除/改绑影片不再引用的演员/实体）
        conn.execute(
            "DELETE FROM main.actors WHERE NOT EXISTS "
            "(SELECT 1 FROM main.movie_actors ma WHERE ma.actor_id = actors.actor_id)")
        conn.execute(
            "DELETE FROM main.entities WHERE NOT EXISTS ("
            "SELECT 1 FROM main.movies m WHERE "
            "(entities.kind = 'maker' AND m.maker_id = entities.entity_id) OR "
            "(entities.kind = 'publisher' AND m.publisher_id = entities.entity_id) OR "
            "(entities.kind = 'series' AND m.series_id = entities.entity_id) OR "
            "(entities.kind = 'director' AND m.director_id = entities.entity_id))")

        _collect_table_stats(conn, stats, meta)
        stats["taxonomy_digest"] = cur_digest
        stats["mode"] = "incremental"
        conn.execute("DELETE FROM main.meta")
        write_meta(conn, src, stats)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def _collect_table_stats(conn: sqlite3.Connection, stats: dict, meta: dict) -> None:
    def _cnt(tbl: str) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM main.{tbl}").fetchone()[0]

    stats["movies"] = _cnt("movies")
    stats["movie_actors"] = _cnt("movie_actors")
    stats["actors"] = _cnt("actors")
    stats["entities"] = _cnt("entities")
    stats["preview_images"] = _cnt("preview_images")
    stats["play_sources"] = _cnt("play_sources")
    stats["related_movies"] = _cnt("related_movies")
    stats["magnet_app"] = conn.execute(
        "SELECT COUNT(*) FROM main.magnets WHERE source = 'app'").fetchone()[0]
    stats["magnet_web"] = conn.execute(
        "SELECT COUNT(*) FROM main.magnets WHERE source = 'web'").fetchone()[0]
    stats["missing_detail"] = int(meta.get("missing_detail_count", 0) or 0)
    stats["bad_json"] = int(meta.get("bad_json_count", 0) or 0)
    stats["parsed_at"] = meta.get("parsed_at", "")
    stats["raw_tags_built_at"] = meta.get("raw_tags_built_at", "")


def _finalize_db(tmp: Path, stats: dict, quiet: bool, vacuum: bool) -> None:
    """对写好的临时库做 journal 收尾 / 可选 VACUUM / ANALYZE / 完整性校验。"""
    conn = sqlite3.connect(str(tmp), timeout=60, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        if vacuum:
            t0 = time.time()
            conn.execute("VACUUM")
            if not quiet:
                print(f"  {'vacuum':16s} {'':9s}     {time.time() - t0:6.1f}s")
        t0 = time.time()
        for tbl in ("tags", "tag_aliases", "movie_tags", "panel_items", "concepts",
                    "concept_tags"):
            conn.execute(f"ANALYZE {tbl}")
        conn.execute("PRAGMA optimize")
        if not quiet:
            print(f"  {'analyze':16s} {'':9s}     {time.time() - t0:6.1f}s")
        check = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise SystemExit(f"新库 integrity_check 失败：{check}")
    finally:
        conn.close()


def _mark_changed_magnets(conn: sqlite3.Connection) -> int:
    """把源库磁力表与目标 magnets 不一致的影片并入 temp.changed，返回新增影片数。

    覆盖「爬虫只往 src.magnets / src.web_ed2k 加行，没更新 src.movies 时间戳」以及磁力被删/改：
    按 movie_id 聚合比对行数、最新 created_at、hash/name 长度和与 size 和。
    与导入规则一致：有 src.magnets 行的影片不再看 web_ed2k；仅纳入 src.movies 里仍存在的影片。
    """
    has_web = _table_exists(conn, "src", "web_ed2k")
    web_sql = (
        " UNION ALL SELECT w.movie_id, w.created_at, w.hash, w.name, w.size"
        " FROM src.web_ed2k w WHERE NOT EXISTS ("
        " SELECT 1 FROM src.magnets g WHERE g.movie_id = w.movie_id)"
        if has_web else "")
    conn.execute("DROP TABLE IF EXISTS temp.src_magnet_fp")
    conn.execute(
        "CREATE TEMP TABLE src_magnet_fp AS "
        "SELECT movie_id, COUNT(*) AS c, "
        " COALESCE(MAX(NULLIF(TRIM(created_at), '')), '') AS mx, "
        " COALESCE(SUM(LENGTH(COALESCE(hash, ''))), 0) AS hl, "
        " COALESCE(SUM(LENGTH(COALESCE(name, ''))), 0) AS nl, "
        " COALESCE(SUM(COALESCE(size, 0)), 0) AS sz "
        "FROM ("
        " SELECT g.movie_id AS movie_id, g.created_at AS created_at, g.hash AS hash,"
        "  g.name AS name, g.size AS size FROM src.magnets g"
        + web_sql +
        ") GROUP BY movie_id")
    conn.execute("CREATE UNIQUE INDEX temp.idx_src_magnet_fp ON src_magnet_fp(movie_id)")
    before = conn.execute("SELECT COUNT(*) FROM temp.changed").fetchone()[0]
    # 1) 源库有磁力（或与目标不一致）的影片
    conn.execute(
        "INSERT OR IGNORE INTO temp.changed (id) "
        "SELECT s.movie_id FROM temp.src_magnet_fp s "
        "JOIN src.movies sm ON sm.id = s.movie_id "
        "LEFT JOIN ("
        " SELECT movie_id, COUNT(*) AS c,"
        "  COALESCE(MAX(NULLIF(TRIM(created_at), '')), '') AS mx,"
        "  COALESCE(SUM(LENGTH(COALESCE(hash, ''))), 0) AS hl,"
        "  COALESCE(SUM(LENGTH(COALESCE(name, ''))), 0) AS nl,"
        "  COALESCE(SUM(COALESCE(size, 0)), 0) AS sz"
        " FROM main.magnets GROUP BY movie_id"
        ") t ON t.movie_id = s.movie_id "
        "WHERE t.movie_id IS NULL OR t.c <> s.c OR t.mx <> s.mx"
        " OR t.hl <> s.hl OR t.nl <> s.nl OR t.sz <> s.sz")
    # 2) 目标库有磁力但源库已没有的影片（磁力被全部删除）
    conn.execute(
        "INSERT OR IGNORE INTO temp.changed (id) "
        "SELECT t.movie_id FROM (SELECT DISTINCT movie_id FROM main.magnets) t "
        "JOIN src.movies sm ON sm.id = t.movie_id "
        "LEFT JOIN temp.src_magnet_fp s ON s.movie_id = t.movie_id "
        "WHERE s.movie_id IS NULL")
    after = conn.execute("SELECT COUNT(*) FROM temp.changed").fetchone()[0]
    conn.execute("DROP TABLE temp.src_magnet_fp")
    return after - before


def incremental_build(src: Path, dst: Path, *, user_db: "Path | str | None" = None,
                      vacuum: bool = False, quiet: bool = False) -> dict:
    """增量构建：基于现有 dst 工作副本，只重解析源库中新增/有更新的影片，并重算标签相关表。

    前置：dst 已存在且为 schema v3；taxonomy 未变化（由 meta.taxonomy_digest 校验，
    变化时请改用 materialize_from_parsed / 全量构建）。
    """
    src = Path(src).expanduser().resolve()
    dst = Path(dst).expanduser().resolve()
    if not src.exists():
        raise SystemExit(f"找不到源数据库：{src}")
    if not dst.exists():
        raise SystemExit(f"找不到现有展示库：{dst}（首次构建请用全量构建）")
    errs = taxonomy.validate()
    if errs:
        raise SystemExit("taxonomy 校验失败：\n  " + "\n  ".join(errs))
    user_db = _resolve_user_db(user_db, dst)
    tmp = dst.with_name(dst.name + ".building")
    if tmp.exists():
        tmp.unlink()
    t_all = time.time()
    if not quiet:
        print(f"[增量] 源库: {src}")
        print(f"[增量] 基准库: {dst}（工作副本 {tmp.name}）")
    stats = _new_stats()
    conn = None
    ok = False
    keep_tmp = False
    try:
        shutil.copyfile(dst, tmp)
        conn = sqlite3.connect(_sqlite_uri(tmp, "rwc"), uri=True,
                               timeout=60, isolation_level=None)
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-262144")
        uri = _sqlite_uri(src, "ro").replace("'", "''")
        # 离线构建专用：只读 ATTACH 爬虫源库（运行期服务绝不 ATTACH）
        conn.execute(f"ATTACH DATABASE '{uri}' AS src")
        for required in ("movies", "movie_raw", "magnets"):
            if not _table_exists(conn, "src", required):
                raise SystemExit(f"源库缺少表 {required}，不是爬虫主库？")

        meta = dict(conn.execute("SELECT key, value FROM main.meta").fetchall())
        if meta.get("schema_version") != SCHEMA_VERSION:
            raise SystemExit("现有展示库不是 schema v3，无法增量构建。")
        cur_digest = _taxonomy_digest()
        old_digest = meta.get("taxonomy_digest", "")
        if old_digest != cur_digest:
            raise SystemExit(
                f"taxonomy 已变化（{old_digest or '无'} -> {cur_digest}）：增量模式不适用，"
                "请改用 --from-parsed（物化阶段，快）或完整重建。")

        # 兼容旧库：补 magnets_latest_at 列 / 索引，新加列时先整表回填
        added_col = _ensure_magnets_latest_column(conn)
        for sql in COMPAT_INDEX_SQL:
            conn.execute(sql)
        if added_col:
            _backfill_magnets_latest(conn, quiet=quiet)

        changed_n, deleted_n = _mark_changed_movies(conn)
        # 磁力表差异检测：爬虫只加/删 magnets（或 web_ed2k）行、没动 movies 时间戳时也能纳入变化
        mag_changed_n = _mark_changed_magnets(conn)
        changed_n += mag_changed_n
        stats["changed"] = changed_n
        stats["deleted"] = deleted_n
        stats["magnet_changed"] = mag_changed_n
        if not quiet:
            print(f"[增量] 变化影片 {changed_n} 部（其中磁力表差异 {mag_changed_n} 部），"
                  f"删除影片 {deleted_n} 部")
        needs_scrub = conn.execute(
            "SELECT EXISTS(SELECT 1 FROM main.magnets WHERE pikpak_url IS NOT NULL "
            "OR (LOWER(COALESCE(type, '')) <> 'ed2k' AND url IS NOT NULL))").fetchone()[0]
        # 磁力计数与 magnets 实际行数不一致（如旧库 745 部「标有磁力但无行」）也要重写
        needs_count_fix = conn.execute(
            "SELECT EXISTS(SELECT 1 FROM main.movies m WHERE m.magnets_count <> "
            "(SELECT COUNT(*) FROM main.magnets g WHERE g.movie_id = m.id))").fetchone()[0]
        if (changed_n == 0 and deleted_n == 0 and not added_col and not needs_scrub
                and not needs_count_fix):
            if not quiet:
                print("[增量] 无变化，直接结束（未重写目标库）")
            conn.close()
            conn = None
            if tmp.exists():
                tmp.unlink()
            ok = True
            return {"src": str(src), "dst": str(dst), "size": dst.stat().st_size,
                    "tables": stats, "unchanged": True}

        _apply_changes(conn, stats, meta, cur_digest, user_db, quiet, changed_n, src)

        conn.execute("DETACH DATABASE src")
        conn.close()
        conn = None

        _finalize_db(tmp, stats, quiet, vacuum)

        size = tmp.stat().st_size
        try:
            os.replace(tmp, dst)
        except PermissionError as exc:
            keep_tmp = True
            raise SystemExit(
                f"新库已生成在 {tmp}，但无法替换 {dst}（可能展示站服务正在占用该文件）：{exc}\n"
                f"请停止展示站服务后重试，或手动替换。")
        ok = True
        if not quiet:
            print(f"[增量] 完成: {dst}（{size / 1048576:.1f} MB，总耗时 {time.time() - t_all:.1f}s）")
            print(f"  taxonomy: tags={stats['tags']} aliases={stats['aliases']} "
                  f"panel_items={stats['panel_items']} (dropped {stats['panel_item_dropped']}) "
                  f"concepts={stats['concepts']} concept_tags={stats['concept_tags']}")
        return {"src": str(src), "dst": str(dst), "size": size, "tables": stats}
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        if not ok and not keep_tmp and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _mark_changed_movies(conn: sqlite3.Connection) -> "tuple[int, int]":
    """比较源库 updated_at（4 个时间戳最大值）与旧库 movies.updated_at，填充 temp.changed/deleted。"""
    conn.execute("CREATE TEMP TABLE changed (id TEXT PRIMARY KEY) WITHOUT ROWID")
    conn.execute("CREATE TEMP TABLE deleted (id TEXT PRIMARY KEY) WITHOUT ROWID")
    src_updated_expr = (
        "NULLIF(MAX(COALESCE(s.detail_fetched_at, 0), COALESCE(s.magnets_fetched_at, 0), "
        "COALESCE(s.list_seen_at, 0), COALESCE(s.preview_video_fetched_at, 0)), 0)")
    conn.execute(
        "INSERT INTO changed SELECT s.id FROM src.movies s "
        "LEFT JOIN main.movies m ON m.id = s.id "
        f"WHERE m.id IS NULL OR {src_updated_expr} IS NOT m.updated_at")
    conn.execute(
        "INSERT INTO deleted SELECT m.id FROM main.movies m "
        "LEFT JOIN src.movies s ON s.id = m.id WHERE s.id IS NULL")
    changed_n = conn.execute("SELECT COUNT(*) FROM changed").fetchone()[0]
    deleted_n = conn.execute("SELECT COUNT(*) FROM deleted").fetchone()[0]
    return changed_n, deleted_n
