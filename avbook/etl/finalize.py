"""ETL 收尾编排：标签词表/别名/面板/概念统一构建与 meta 写入。

供全量物化（materialize）与增量构建（incremental）共用，消除两阶段重复维护同一套词表收尾步骤。
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from .ddl import SCHEMA_VERSION
from .overrides import (
    build_alias_map, build_tag_name_index, import_aliases, import_concepts,
    import_panel_items, insert_tags, validate_user_tag_overrides,
)


def write_meta(conn: sqlite3.Connection, src: Path, stats: dict) -> None:
    """写入 meta 构建统计键值（覆盖可解析条数使用 tag_overrides_resolvable）。"""
    rows = [
        ("schema_version", SCHEMA_VERSION),
        ("built_at", time.strftime("%Y-%m-%dT%H:%M:%S")),
        ("source_db", str(src)),
        ("movie_count", str(stats.get("movies", 0))),
        ("missing_detail_count", str(stats.get("missing_detail", 0))),
        ("bad_json_count", str(stats.get("bad_json", 0))),
        ("tag_count", str(stats.get("tags", 0))),
        ("movie_tag_count", str(stats.get("movie_tags", 0))),
        ("tag_alias_count", str(stats.get("aliases", 0))),
        ("panel_item_count", str(stats.get("panel_items", 0))),
        ("panel_item_dropped_count", str(stats.get("panel_item_dropped", 0))),
        ("concept_count", str(stats.get("concepts", 0))),
        ("concept_tag_count", str(stats.get("concept_tags", 0))),
        ("tag_overrides_resolvable", str(stats.get("tag_overrides_resolvable", 0))),
        ("tag_overrides_skipped", str(stats.get("tag_overrides_skipped", 0))),
        ("actor_count", str(stats.get("actors", 0))),
        ("movie_actor_count", str(stats.get("movie_actors", 0))),
        ("entity_count", str(stats.get("entities", 0))),
        ("preview_image_count", str(stats.get("preview_images", 0))),
        ("play_source_count", str(stats.get("play_sources", 0))),
        ("related_count", str(stats.get("related_movies", 0))),
        ("magnet_app_count", str(stats.get("magnet_app", 0))),
        ("magnet_web_count", str(stats.get("magnet_web", 0))),
        ("taxonomy_digest", str(stats.get("taxonomy_digest", ""))),
        ("last_mode", str(stats.get("mode", "full"))),
        ("changed_movies", str(stats.get("changed", 0))),
        ("deleted_movies", str(stats.get("deleted", 0))),
    ]
    if stats.get("parsed_at"):
        rows.append(("parsed_at", str(stats["parsed_at"])))
    if stats.get("raw_tags_built_at"):
        rows.append(("raw_tags_built_at", str(stats["raw_tags_built_at"])))
    conn.executemany("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", rows)


def finalize_tag_tables(conn: sqlite3.Connection, user_db, stats: dict, tag_counts: dict, *,
                        quiet: bool = False, tag_names: "dict | None" = None,
                        alias_votes: "dict | None" = None,
                        base_aliases: "dict | None" = None,
                        reset_existing: bool = False) -> dict:
    """统一构建词表收尾：名称索引/别名表 → 用户覆盖可解析性校验 → 写 tags/aliases/panel/concepts。

    - 主库只保留纯净基座标签，用户覆盖仅做可解析性校验（运行期由查询层叠加）；
    - reset_existing=True 时先清空五张词表（用于增量重建），False 用于新建空表后的物化；
    - 返回构建的 name_index 供调用方复用。
    """
    names = dict(tag_names or {})
    live = {tid for tid, c in tag_counts.items() if c > 0}
    name_index = build_tag_name_index(names, tag_counts, live)
    alias_map = build_alias_map(names, tag_counts, live,
                                alias_votes, base_aliases, name_index)
    validate_user_tag_overrides(
        conn, user_db, stats, tag_counts, quiet,
        tag_names=names, name_index=name_index, alias_map=alias_map)
    if reset_existing:
        for tbl in ("tags", "tag_aliases", "panel_items", "concepts", "concept_tags"):
            conn.execute(f"DELETE FROM {tbl}")
    insert_tags(conn, tag_counts, stats, names)
    import_aliases(conn, stats, alias_votes=alias_votes, tag_names=names,
                   tag_counts=tag_counts, base_aliases=base_aliases, alias_map=alias_map)
    import_panel_items(conn, stats, tag_counts, quiet)
    import_concepts(conn, stats)
    return name_index
