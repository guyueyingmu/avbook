"""
物化阶段：parsed 库 + taxonomy 生成标签表与索引，产出纯净基座主库。
"""
from __future__ import annotations
import json
import os
import shutil
import sqlite3
import time
from pathlib import Path
from avbook import taxonomy
from .ddl import BATCH, COMPAT_INDEX_SQL, TAG_DDL, TAG_INDEX_SQL
from avbook.preview import compact_preview_table
from .overrides import pick_vote_name
from .finalize import finalize_tag_tables, write_meta
from .util import _backfill_magnets_counts, _backfill_magnets_latest, _ensure_magnets_latest_column, _new_stats, _resolve_user_db, _scrub_magnet_urls, _sqlite_uri, _taxonomy_digest

def materialize_from_parsed(parsed_db: Path, dst: Path, *, tag_db: "Path | None" = None,
                            user_db: "Path | str | None" = None,
                            vacuum: bool = False, quiet: bool = False,
                            mode: str = "from_parsed") -> dict:
    """物化阶段（快）：复制 parsed 库 → 用 taxonomy + raw_tags 生成标签相关表 → 原子替换 dst。

    改 taxonomy（panels/aliases/concepts）后只需重跑本阶段，不必重解析源库。
    """
    parsed_db = Path(parsed_db).expanduser().resolve()
    dst = Path(dst).expanduser().resolve()
    if tag_db is None:
        tag_db = parsed_db.with_name(parsed_db.name + ".tags")
    tag_db = Path(tag_db).expanduser().resolve()
    if not parsed_db.exists():
        raise SystemExit(f"找不到解析产物：{parsed_db}（先运行 --parse-only 或完整构建）")
    if not tag_db.exists():
        raise SystemExit(f"找不到 raw_tags 旁路库：{tag_db}（先运行 --parse-only 或完整构建）")
    errs = taxonomy.validate()
    if errs:
        raise SystemExit("taxonomy 校验失败：\n  " + "\n  ".join(errs))
    user_db = _resolve_user_db(user_db, dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".building")
    if tmp.exists():
        tmp.unlink()
    t_all = time.time()
    if not quiet:
        print(f"[物化] 解析库: {parsed_db}（{parsed_db.stat().st_size / 1048576:.1f} MB）")
        print(f"[物化] 目标: {dst}")
        if user_db is not None:
            print(f"[物化] 用户库: {Path(user_db).expanduser().resolve()}（仅校验标签覆盖可解析性，主库保持纯净基座）")
    stats = _new_stats()
    conn = None
    ok = False
    keep_tmp = False
    try:
        shutil.copyfile(parsed_db, tmp)
        conn = sqlite3.connect(_sqlite_uri(tmp, "rwc"), uri=True,
                               timeout=60, isolation_level=None)
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-262144")

        pmeta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        stats["movies"] = int(pmeta.get("movie_count", 0) or 0)
        stats["missing_detail"] = int(pmeta.get("missing_detail_count", 0) or 0)
        stats["bad_json"] = int(pmeta.get("bad_json_count", 0) or 0)
        stats["actors"] = int(pmeta.get("actor_count", 0) or 0)
        stats["movie_actors"] = int(pmeta.get("movie_actor_count", 0) or 0)
        stats["entities"] = int(pmeta.get("entity_count", 0) or 0)
        stats["preview_images"] = int(pmeta.get("preview_image_count", 0) or 0)
        stats["play_sources"] = int(pmeta.get("play_source_count", 0) or 0)
        stats["related_movies"] = int(pmeta.get("related_count", 0) or 0)
        stats["magnet_app"] = int(pmeta.get("magnet_app_count", 0) or 0)
        stats["magnet_web"] = int(pmeta.get("magnet_web_count", 0) or 0)
        stats["parsed_at"] = pmeta.get("parsed_at", "")
        stats["raw_tags_built_at"] = pmeta.get("raw_tags_built_at", "")
        src_str = pmeta.get("source_db", "")

        uri = _sqlite_uri(tag_db, "ro").replace("'", "''")
        # 离线构建专用：只读 ATTACH raw_tags 旁路库（运行期服务绝不 ATTACH）
        conn.execute(f"ATTACH DATABASE '{uri}' AS raw")
        rmeta = dict(conn.execute("SELECT key, value FROM raw.meta").fetchall())
        if pmeta.get("raw_tags_built_at") != rmeta.get("built_at"):
            raise SystemExit(
                f"parsed 库与 raw_tags 旁路库不配对（{pmeta.get('raw_tags_built_at')} != "
                f"{rmeta.get('built_at')}）；请重新运行 --parse-only。")

        for ddl in TAG_DDL:
            conn.execute(ddl)

        tag_counts: dict[str, int] = {}
        name_votes: dict[str, dict[str, int]] = {}   # tag_id -> {规范名: 出现次数}
        fixed_names: dict[str, str] = {}             # tag_id -> 面板规范名（优先）/ 无 id 本地标签名
        alias_votes: dict[tuple[int, str], dict[str, int]] = {}  # (type, 原始名) -> {tag_id: 次数}
        conn.execute("BEGIN")
        try:
            # 标签身份：tag_id = 't{type}:{目标站标签 id}'（无原始 id 的本地标签回退 t{type}:{规范名}）；
            # 同一 (type, id) 多个 name 时面板项规范名优先，否则按归一后名称的众数。
            canonical = taxonomy.canonical
            panel_tag_by_value = taxonomy.panel_tag_by_value
            tag_id_of = taxonomy.tag_id
            sql_mtags = "INSERT INTO movie_tags (movie_id, tag_id) VALUES (?, ?)"
            buf: list = []
            total_mt = 0
            t0 = time.time()
            for mid, t_int, tags_json in conn.execute(
                    "SELECT movie_id, type, tags FROM raw.raw_tags"):
                try:
                    pairs = json.loads(tags_json)
                except (ValueError, TypeError):
                    stats["bad_json"] += 1
                    continue
                if not isinstance(pairs, list):
                    continue
                t_int = int(t_int) if t_int is not None else 0
                seen = set()
                for pair in pairs:
                    if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                        continue
                    raw_id, nm = pair[0], pair[1]
                    rid = None if raw_id is None else str(raw_id).strip() or None
                    nm = "" if nm is None else str(nm).strip()
                    if not rid and not nm:
                        continue
                    if rid:
                        tid = tag_id_of(t_int, rid)
                        if tid not in fixed_names:
                            pn = panel_tag_by_value(t_int, rid)
                            if pn:
                                fixed_names[tid] = pn
                            elif nm:
                                canon = canonical(t_int, nm)
                                votes = name_votes.setdefault(tid, {})
                                votes[canon] = votes.get(canon, 0) + 1
                    else:
                        canon = canonical(t_int, nm)
                        tid = tag_id_of(t_int, canon)
                        fixed_names.setdefault(tid, canon)
                    if nm:
                        av = alias_votes.setdefault((t_int, nm), {})
                        av[tid] = av.get(tid, 0) + 1
                    if tid in seen:
                        continue
                    seen.add(tid)
                    buf.append((mid, tid))
                    tag_counts[tid] = tag_counts.get(tid, 0) + 1
                    total_mt += 1
                    if len(buf) >= BATCH:
                        conn.executemany(sql_mtags, buf)
                        buf.clear()
            if buf:
                conn.executemany(sql_mtags, buf)
                buf.clear()
            stats["movie_tags"] = total_mt
            if not quiet:
                print(f"  {'tag normalize':16s} {total_mt:9d} 行  {time.time() - t0:6.1f}s")

            # 标签显示名：面板规范名 > 众数（并列取字典序小） > tag_id 名称段
            tag_names: dict[str, str] = {}
            for tid in set(tag_counts) | set(fixed_names):
                nm = fixed_names.get(tid)
                if not nm:
                    vote_map = name_votes.get(tid)
                    if vote_map:
                        nm = pick_vote_name(vote_map)
                    else:
                        parsed = taxonomy.parse_tag_id(tid)
                        nm = parsed[1] if parsed else tid
                tag_names[tid] = nm

            finalize_tag_tables(conn, user_db, stats, tag_counts, quiet=quiet,
                                tag_names=tag_names, alias_votes=alias_votes)
            conn.execute("DELETE FROM meta")
            stats["taxonomy_digest"] = _taxonomy_digest()
            stats["mode"] = mode
            write_meta(conn, Path(src_str) if src_str else parsed_db, stats)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise

        # 标签表索引（单事务）
        t0 = time.time()
        conn.execute("BEGIN")
        try:
            for sql in TAG_INDEX_SQL:
                conn.execute(sql)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        if not quiet:
            print(f"  {'tag indexes':16s} {len(TAG_INDEX_SQL):9d} 个  {time.time() - t0:6.1f}s")

        conn.execute("DETACH DATABASE raw")
        conn.close()
        conn = None

        conn = sqlite3.connect(str(tmp), timeout=60, isolation_level=None)
        conn.execute("PRAGMA journal_mode=DELETE")
        # 兼容旧 parsed 库：物化前补列/回填 magnets_latest_at、补索引并压缩 preview_images
        added_col = _ensure_magnets_latest_column(conn)
        conn.execute("BEGIN")
        try:
            if added_col:
                _backfill_magnets_latest(conn, quiet=quiet)
            # 兼容旧 parsed 库：磁力后到但源库 magnets_count 仍为 0 的影片按 magnets 实际行数修复
            _backfill_magnets_counts(conn, quiet=quiet)
            for sql in COMPAT_INDEX_SQL:
                conn.execute(sql)
            _scrub_magnet_urls(conn, quiet=quiet)
            stats["preview_images"] = compact_preview_table(conn, quiet=quiet)
            conn.execute("UPDATE meta SET value = ? WHERE key = 'preview_image_count'",
                         (str(stats["preview_images"]),))
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        if vacuum:
            t0 = time.time()
            conn.execute("VACUUM")
            if not quiet:
                print(f"  {'vacuum':16s} {'':9s}     {time.time() - t0:6.1f}s")
        elif not quiet:
            print(f"  {'vacuum':16s} {'':9s}     跳过（默认关闭，--vacuum 可启用）")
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
        conn.close()
        conn = None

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
            print(f"完成: {dst}（{size / 1048576:.1f} MB，总耗时 {time.time() - t_all:.1f}s）")
            print(f"  taxonomy: tags={stats['tags']} aliases={stats['aliases']} "
                  f"panel_items={stats['panel_items']} (dropped {stats['panel_item_dropped']}) "
                  f"concepts={stats['concepts']} concept_tags={stats['concept_tags']}")
        return {"src": src_str, "dst": str(dst), "parsed_db": str(parsed_db),
                "size": size, "tables": stats}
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
