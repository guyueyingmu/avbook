#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/check_taxonomy.py —— 标签分类数据自检（taxonomy TOML 静态校验 + 展示库 v3 数据校验）。

检查项：
  [1] taxonomy 静态校验（taxonomy.validate()）：
      - 同 type 内参数重复 / value 重复 / 标签重复；
      - 别名指向自身、空值、别名链；
      - 概念引用了不存在的 type 或空名。
  [2] 展示库 panel_items 完整性（需主库为 schema v3）：
      - panel_items.tag_id 在 tags 中不存在；
      - panel_items.type 与 tags.type 不一致；
      - panel_items.tag_id 不符合 v3 规则（应为 t{type}:{value}）；
      - 面板声明的项在构建期被丢弃（库中无标签 / 该 type 0 部影片）。
  [3] 展示库 tag_aliases / concept_tags 引用的 tag_id 是否存在。
  [4] 展示库 tags 计数为 0 的标签；panel_items 指向 0 部影片的标签。
  [5] 各类别未被面板覆盖的高频标签（疑似漏配别名 / 简繁变体）。

无主库或主库不是 v3 时只做静态检查（[1]）。

用法：
  .venv\\Scripts\\python.exe tools\\check_taxonomy.py
  .venv\\Scripts\\python.exe tools\\check_taxonomy.py --db data\\javdb.db --top 20 --strict
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from avbook import taxonomy  # noqa: E402

DEFAULT_DB = ROOT / "data" / "javdb.db"

_V2_TABLES = {"tags", "tag_aliases", "panel_items", "concepts", "concept_tags", "movie_tags"}


def _declared_items() -> set:
    """taxonomy 面板声明的全部标签项：{(type, param, value)}。"""
    out = set()
    for t in sorted(taxonomy.PANELS):
        for param, value, _label, _tag in taxonomy.tag_items(t):
            out.add((int(t), param, str(value)))
    return out


def db_checks(db_path: Path, top: int) -> dict:
    """对 schema v3 主库做数据一致性检查；不是 v3 时返回 None。"""
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if not _V2_TABLES.issubset(tables):
            return None
        res: dict = {}
        res["bad_panel"] = con.execute(
            "SELECT pi.type, pi.param, pi.value, pi.label, pi.tag_id FROM panel_items pi "
            "LEFT JOIN tags t ON t.tag_id=pi.tag_id WHERE t.tag_id IS NULL").fetchall()
        res["type_mismatch"] = con.execute(
            "SELECT pi.type, pi.param, pi.value, pi.tag_id, t.type FROM panel_items pi "
            "JOIN tags t ON t.tag_id=pi.tag_id WHERE t.type<>pi.type").fetchall()
        expected_panel = {}
        for t in taxonomy.PANELS:
            for param, value, _label, _tag in taxonomy.tag_items(t):
                expected_panel[(int(t), param, str(value))] = taxonomy.tag_id(int(t), value)
        res["panel_id_mismatch"] = []
        for t, param, value, tid in con.execute(
                "SELECT type, param, value, tag_id FROM panel_items"):
            exp = expected_panel.get((int(t), str(param), str(value)))
            if exp and exp != tid:
                res["panel_id_mismatch"].append((int(t), str(param), str(value), tid, exp))
        actual = {(int(r[0]), str(r[1]), str(r[2])) for r in con.execute(
            "SELECT type, param, value FROM panel_items")}
        res["dropped"] = sorted(_declared_items() - actual)
        res["bad_alias"] = con.execute(
            "SELECT ta.type, ta.raw_name, ta.tag_id FROM tag_aliases ta "
            "LEFT JOIN tags t ON t.tag_id=ta.tag_id WHERE t.tag_id IS NULL").fetchall()
        res["bad_concept"] = con.execute(
            "SELECT ct.concept_id, ct.tag_id FROM concept_tags ct "
            "LEFT JOIN tags t ON t.tag_id=ct.tag_id WHERE t.tag_id IS NULL").fetchall()
        res["zero_tags"] = con.execute(
            "SELECT tag_id, type, name FROM tags WHERE movie_count<=0").fetchall()
        res["zero_panel"] = con.execute(
            "SELECT pi.type, pi.param, pi.value, pi.label, pi.tag_id FROM panel_items pi "
            "JOIN tags t ON t.tag_id=pi.tag_id WHERE t.movie_count<=0").fetchall()
        covered: dict = {}
        for t, tid in con.execute("SELECT type, tag_id FROM panel_items"):
            covered.setdefault(int(t), set()).add(tid)
        gaps: dict = {}
        for t in sorted(taxonomy.PANELS):
            rows = con.execute(
                "SELECT tag_id, name, movie_count FROM tags WHERE type=? "
                "ORDER BY movie_count DESC", (int(t),)).fetchall()
            gaps[t] = [(int(c or 0), str(n)) for tid, n, c in rows
                       if tid not in covered.get(int(t), set())][:top]
        res["gaps"] = gaps
        return res
    finally:
        con.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="taxonomy 标签分类数据自检")
    ap.add_argument("--db", default=str(DEFAULT_DB), help=f"展示库路径（默认 {DEFAULT_DB}）")
    ap.add_argument("--top", type=int, default=15, help="每个类别输出前 N 个未覆盖高频标签")
    ap.add_argument("--strict", action="store_true",
                    help="把「被丢弃的面板项 / 0 部影片的面板项」也视为错误")
    args = ap.parse_args(argv)

    errs = taxonomy.validate()
    print(f"[1] taxonomy 静态校验：{len(errs)} 个问题")
    for e in errs[:50]:
        print(f"    {e}")

    db_path = Path(args.db).expanduser()
    if not db_path.is_file():
        print(f"\n未找到主库 {db_path}，跳过库内检查（仅做静态校验）。")
        return 1 if errs else 0

    res = db_checks(db_path, args.top)
    if res is None:
        print(f"\n主库 {db_path} 不是 schema v3（缺少 tags/panel_items/concept_tags 等表），"
              "请先用 tools/build_site_db.py 重建；跳过库内检查。")
        return 1 if errs else 0

    print(f"\n[2] panel_items 指向不存在的标签：{len(res['bad_panel'])}")
    for t, param, val, label, tid in res["bad_panel"][:30]:
        print(f"    type{t}: {param}={val} {label!r} tag_id={tid!r}")
    print(f"     panel_items 与 tags 的 type 不一致：{len(res['type_mismatch'])}")
    for t, param, val, tid, tt in res["type_mismatch"][:30]:
        print(f"    type{t}: {param}={val} tag_id={tid!r} 实际 type={tt}")
    print(f"     panel_items.tag_id 不符合 v3 规则（应为 t{{type}}:{{value}}）："
          f"{len(res['panel_id_mismatch'])}")
    for t, param, val, tid, exp in res["panel_id_mismatch"][:30]:
        print(f"    type{t}: {param}={val} tag_id={tid!r} 期望 {exp!r}")
    print(f"     面板声明但构建期被丢弃的项：{len(res['dropped'])}")
    for t, param, val in res["dropped"][:30]:
        print(f"    type{t}: {param}={val}")

    print(f"\n[3] tag_aliases 指向不存在的标签：{len(res['bad_alias'])}")
    for t, raw, tid in res["bad_alias"][:30]:
        print(f"    type{t}: {raw!r} -> {tid!r}")
    print(f"    concept_tags 指向不存在的标签：{len(res['bad_concept'])}")
    for cid, tid in res["bad_concept"][:30]:
        print(f"    concept {cid!r} -> {tid!r}")

    print(f"\n[4] tags 计数为 0 的标签：{len(res['zero_tags'])}")
    for tid, t, name in res["zero_tags"][:30]:
        print(f"    type{t}: {name!r} ({tid})")
    print(f"    panel_items 指向 0 部影片的标签：{len(res['zero_panel'])}")
    for t, param, val, label, tid in res["zero_panel"][:30]:
        print(f"    type{t}: {param}={val} {label!r} tag_id={tid!r}")

    print("\n[5] 各类别未被面板覆盖的高频标签（疑似漏配别名 / 简繁变体）：")
    for t in sorted(res["gaps"]):
        print(f"    type{t}: " + ", ".join(f"{nm}({c})" for c, nm in res["gaps"][t]))

    hard = (errs or res["bad_panel"] or res["type_mismatch"]
            or res["panel_id_mismatch"] or res["bad_alias"] or res["bad_concept"])
    soft = res["dropped"] or res["zero_panel"]
    return 1 if (hard or (args.strict and soft)) else 0


if __name__ == "__main__":
    raise SystemExit(main())
