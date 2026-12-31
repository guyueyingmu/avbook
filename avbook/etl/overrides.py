"""
ETL 标签名/别名/面板映射构建与用户覆盖可解析性校验（主库不写用户覆盖）。
"""
from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from avbook import taxonomy
from .util import _sqlite_uri, _table_exists


_NUM_TAG_ID_RE = re.compile(r"t(\d+):(\d+)")

def _tag_type_of(tid: str) -> "int | None":
    parsed = taxonomy.parse_tag_id(tid)
    return parsed[0] if parsed else None

def pick_vote_name(votes: dict) -> str:
    """众数（并列取字典序最小）。"""
    return min(votes.items(), key=lambda kv: (-kv[1], kv[0]))[0]

def build_tag_name_index(tag_names: dict, tag_counts: dict, live_tids: set) -> dict:
    """(type, 标签名) -> tag_id：面板项规范名优先（t{type}:{value}）；
    其余 live 标签按显示名索引，重名时取影片数多者（并列取字典序小）。"""
    idx: dict = {}
    for t_int in sorted(taxonomy.PANELS):
        for _param, value, _label, tag in taxonomy.tag_items(t_int):
            tid = taxonomy.tag_id(t_int, value)
            if tid in live_tids:
                idx[(t_int, tag)] = tid
    other: dict = {}
    for tid in live_tids:
        nm = tag_names.get(tid)
        if not nm:
            continue
        t_int = _tag_type_of(tid)
        if t_int is None:
            continue
        key = (t_int, nm)
        if key in idx:
            continue
        prev = other.get(key)
        if prev is None or ((-int(tag_counts.get(tid, 0)), tid)
                            < (-int(tag_counts.get(prev, 0)), prev)):
            other[key] = tid
    idx.update(other)
    return idx

def build_alias_map(tag_names: dict, tag_counts: dict, live_tids: set,
                     alias_votes: "dict | None" = None,
                     base_aliases: "dict | None" = None,
                     name_index: "dict | None" = None) -> dict:
    """(type, 原始名) -> tag_id：数据观测别名（众数）优先，其次继承旧表，最后 taxonomy.ALIASES 兜底。"""
    if name_index is None:
        name_index = build_tag_name_index(tag_names, tag_counts, live_tids)
    aliases: dict = {}
    if base_aliases:
        for key, tid in base_aliases.items():
            if tid in live_tids:
                aliases[key] = tid
    if alias_votes:
        for key, votes in alias_votes.items():
            items = [(tid, c) for tid, c in votes.items() if tid in live_tids]
            if not items:
                continue
            aliases[key] = min(items, key=lambda kv: (-kv[1], kv[0]))[0]
    for t_int, m in sorted(taxonomy.ALIASES.items()):
        for raw, canon in m.items():
            key = (int(t_int), raw)
            if key in aliases:
                continue
            tid = name_index.get((int(t_int), canon))
            if tid:
                aliases[key] = tid
    return aliases

def _panel_tid_for_name(mtype: int, name: str) -> "str | None":
    """本类别面板规范名 → 面板项 tag_id（t{type}:{value}）；不在面板返回 None。"""
    if not name:
        return None
    for _param, value, _label, tag in taxonomy.tag_items(mtype):
        if tag == name:
            return taxonomy.tag_id(mtype, value)
    return None

def _resolve_override_target(mtype: int, tid: str, tname: str,
                             tag_names: dict, name_index: dict,
                             alias_map: dict) -> "str | None":
    """用户覆盖记录（旧/新格式）→ 当前 schema v3 的 tag_id；解析不到返回 None。

    优先级：新格式 tag_id 直接命中 → tag_name 归一/别名/面板名 → 新格式面板值 →
    旧 t{type}:名（名字找不到则本地回退 t{type}:规范名）→ 旧数字面板值。
    """
    if tid in tag_names and _tag_type_of(tid) == mtype:
        return tid
    canon = taxonomy.canonical(mtype, tname) if tname else ""
    if tname:
        target = (name_index.get((mtype, canon))
                  or alias_map.get((mtype, tname))
                  or alias_map.get((mtype, canon))
                  or _panel_tid_for_name(mtype, canon))
        if target:
            return target
    m = _NUM_TAG_ID_RE.fullmatch(tid) if tid else None
    if m and int(m.group(1)) == mtype:
        # 明确的新格式 tag_id 但当前词表无此标签：仅本类别面板项允许补建
        pn = taxonomy.panel_tag_by_value(mtype, m.group(2))
        if pn and (not canon or canon == pn):
            return tid
        return None
    parsed = taxonomy.parse_tag_id(tid) if tid else None
    if parsed and parsed[0] == mtype and parsed[1]:
        nm2 = parsed[1]
        c2 = taxonomy.canonical(mtype, nm2)
        target = (name_index.get((mtype, c2))
                  or alias_map.get((mtype, nm2))
                  or alias_map.get((mtype, c2))
                  or _panel_tid_for_name(mtype, c2))
        if target:
            return target
        return taxonomy.tag_id(mtype, c2)   # 本地回退（无原始 id 的标签）
    if tid:
        pn = taxonomy.panel_tag_by_value(mtype, tid)
        if pn:
            return taxonomy.tag_id(mtype, tid)
    return None

def _display_name_for_tid(tid: str, mtype: int, hint: str = "") -> str:
    """新补建标签的显示名：面板规范名优先，否则规范名/提示名，最后 tag_id 名称段。"""
    parsed = taxonomy.parse_tag_id(tid)
    if not parsed:
        return hint or tid
    pn = taxonomy.panel_tag_by_value(mtype, parsed[1])
    if pn:
        return pn
    c = taxonomy.canonical(mtype, hint or parsed[1])
    return c or parsed[1]

def validate_user_tag_overrides(conn: sqlite3.Connection, user_db: "Path | None",
                              stats: dict, tag_counts: dict, quiet: bool = False,
                              *, tag_names: "dict | None" = None,
                              name_index: "dict | None" = None,
                              alias_map: "dict | None" = None) -> None:
    """校验并统计用户库 movie_tag_overrides 在新基座上的可解析条数（不写 movie_tags）。

    schema v3：tag_id = 't{type}:{目标站标签 id}'（本地标签回退 t{type}:{规范名}）。
    旧记录按 tag_name/面板值解析校验。主库保持纯净基座，运行期由查询层叠加覆盖。
    """
    stats.setdefault("tag_overrides_resolvable", 0)
    stats.setdefault("tag_overrides_skipped", 0)
    if user_db is None:
        return
    user_db = Path(user_db).expanduser().resolve()
    if not user_db.exists():
        if not quiet:
            print(f"  {'tag overrides':16s} {'':9s}    未找到用户库 {user_db}，跳过")
        return
    t0 = time.time()
    if tag_names is None:
        tag_names = {r[0]: r[1] for r in conn.execute(
            "SELECT tag_id, name FROM main.tags").fetchall()}
    if name_index is None or alias_map is None:
        live = {tid for tid, c in tag_counts.items() if c > 0}
        if name_index is None:
            name_index = build_tag_name_index(tag_names, tag_counts, live)
        if alias_map is None:
            alias_map = build_alias_map(tag_names, tag_counts, live, None, None, name_index)
    ucon = None
    try:
        ucon = sqlite3.connect(_sqlite_uri(user_db, "ro"), uri=True, timeout=10)
        if not _table_exists(ucon, "main", "movie_tag_overrides"):
            rows = []
        else:
            cols = {r[1] for r in ucon.execute("PRAGMA main.table_info(movie_tag_overrides)")}
            if "tag_name" in cols:
                rows = ucon.execute(
                    "SELECT movie_id, tag_id, tag_name, action FROM movie_tag_overrides").fetchall()
            else:
                rows = [(r[0], r[1], "", r[2]) for r in ucon.execute(
                    "SELECT movie_id, tag_id, action FROM movie_tag_overrides").fetchall()]
    finally:
        if ucon is not None:
            ucon.close()

    # 批量预取影片类别（每批 500 个 ID，消除逐行 SELECT N+1）
    wanted_mids = sorted({str(r[0] or "").strip() for r in rows
                          if str(r[0] or "").strip() and r[3] in ("add", "remove")})
    type_map: dict = {}
    for i in range(0, len(wanted_mids), 500):
        chunk = wanted_mids[i:i + 500]
        ph = ",".join("?" * len(chunk))
        for mid_val, mtype_val in conn.execute(
                f"SELECT id, type FROM movies WHERE id IN ({ph})", chunk):
            type_map[str(mid_val)] = int(mtype_val) if mtype_val is not None else None

    applied = skipped = 0
    for mid, tid, tname, action in rows:
        mid = str(mid or "").strip()
        tid = str(tid or "").strip()
        tname = str(tname or "").strip()
        if not mid or action not in ("add", "remove"):
            skipped += 1
            continue
        mtype = type_map.get(mid)
        if mtype is None:
            skipped += 1
            continue
        target = _resolve_override_target(mtype, tid, tname, tag_names,
                                          name_index, alias_map)
        if target is None:
            skipped += 1
            continue
        if target not in tag_names:
            tag_names[target] = _display_name_for_tid(target, mtype, tname)
        # 主库保持纯净原始标签基座，不再把用户覆盖写入 movie_tags；
        # 运行期由查询层叠加用户库 movie_tag_overrides，「重置覆盖」可随时恢复原始基座。
        applied += 1
    stats["tag_overrides_resolvable"] = applied
    stats["tag_overrides_skipped"] = skipped
    if not quiet:
        print(f"  {'tag overrides':16s} {applied:9d} 条用户覆盖由运行期叠加（主库保留纯净基座，跳过 {skipped}）  "
              f"{time.time() - t0:6.1f}s")

def insert_tags(conn: sqlite3.Connection, tag_counts: dict, stats: dict,
                 tag_names: "dict | None" = None) -> None:
    """按最终计数写 tags 词表（tag_id = t{type}:{目标站标签 id}，name 为展示名）。"""
    tag_names = tag_names or {}
    rows = []
    for tid, cnt in tag_counts.items():
        if cnt <= 0:
            continue
        parsed = taxonomy.parse_tag_id(tid)
        if not parsed:
            continue
        t_int = parsed[0]
        name = tag_names.get(tid) or parsed[1]
        rows.append((tid, t_int, name, int(cnt)))
    conn.executemany(
        "INSERT INTO tags (tag_id, type, name, movie_count) VALUES (?, ?, ?, ?)", rows)
    stats["tags"] = len(rows)

def import_aliases(conn: sqlite3.Connection, stats: dict, *,
                   alias_votes: "dict | None" = None,
                   tag_names: "dict | None" = None,
                   tag_counts: "dict | None" = None,
                   base_aliases: "dict | None" = None,
                   alias_map: "dict | None" = None) -> None:
    """写入 tag_aliases（原始名 → tag_id：数据观测众数 + taxonomy 别名兜底）。"""
    tag_names = tag_names or {}
    tag_counts = tag_counts or {}
    if alias_map is None:
        live = {tid for tid, c in tag_counts.items() if c > 0}
        alias_map = build_alias_map(tag_names, tag_counts, live,
                                    alias_votes, base_aliases)
    rows = [(int(t), raw, tid) for (t, raw), tid in sorted(alias_map.items())]
    conn.executemany(
        "INSERT OR IGNORE INTO tag_aliases (type, raw_name, tag_id) VALUES (?, ?, ?)", rows)
    stats["aliases"] = len(rows)

def import_panel_items(conn: sqlite3.Connection, stats: dict, tag_counts: dict,
                        quiet: bool = False) -> None:
    """按 taxonomy 面板写 panel_items：丢弃库中无标签 / 该 type 0 部影片 / 重复项。
    面板项 tag_id = t{type}:{value}（value 即目标站标签 id）。"""
    rows, dropped = [], []
    for t_int in sorted(taxonomy.PANELS):
        seen = set()
        sort = 0
        for param, value, label, tag in taxonomy.tag_items(t_int):
            tid = taxonomy.tag_id(t_int, value)
            cnt = tag_counts.get(tid, 0)
            if cnt <= 0:
                dropped.append((t_int, param, value, label, tag))
                continue
            if tid in seen:
                dropped.append((t_int, param, value, label, tag))
                continue
            seen.add(tid)
            rows.append((t_int, param, value, label, tid, sort))
            sort += 1
    conn.executemany(
        "INSERT INTO panel_items (type, param, value, label, tag_id, sort) "
        "VALUES (?, ?, ?, ?, ?, ?)", rows)
    stats["panel_items"] = len(rows)
    stats["panel_item_dropped"] = len(dropped)
    if not quiet:
        msg = f"丢弃 {len(dropped)} 项（无对应标签/该 type 0 部影片/重复）" if dropped else "全部有效"
        print(f"  {'panel items':16s} {len(rows):9d} 项  {msg}")

def import_concepts(conn: sqlite3.Connection, stats: dict) -> None:
    """按 tags + taxonomy.concept_of 生成跨类型概念桥（只服务演员页芯片 / f=single）。"""
    concepts: dict = {}
    concept_tags = []
    for tid, t_int, name in conn.execute("SELECT tag_id, type, name FROM tags"):
        cid = taxonomy.concept_of(int(t_int), str(name))
        concepts.setdefault(cid, cid)
        concept_tags.append((cid, tid))
    conn.executemany("INSERT INTO concepts (concept_id, name) VALUES (?, ?)",
                     [(c, n) for c, n in concepts.items()])
    conn.executemany("INSERT INTO concept_tags (concept_id, tag_id) VALUES (?, ?)", concept_tags)
    stats["concepts"] = len(concepts)
    stats["concept_tags"] = len(concept_tags)
