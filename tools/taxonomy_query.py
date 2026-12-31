#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/taxonomy_query.py —— 只读查询 avbook/taxonomy/*.toml（无需整读 TOML 文件，省 token）。

子命令：
  find <关键词> [--type N]     按面板 label/tag、别名、概念搜索，输出 tag_id 与来源
  panel <type> [--kind K]      列出某类别面板分类与条目（K: basic/year/duration/tag）
  show <tag_id>                解析 tag_id（t{type}:{value 或 名称}）的含义
  validate                     执行 taxonomy.validate() 静态校验

用法：
  .venv\\Scripts\\python.exe tools\\taxonomy_query.py find 巨乳
  .venv\\Scripts\\python.exe tools\\taxonomy_query.py find 巨乳 --type 0 --json
  .venv\\Scripts\\python.exe tools\\taxonomy_query.py panel 0 --kind tag
  .venv\\Scripts\\python.exe tools\\taxonomy_query.py show t0:390
  .venv\\Scripts\\python.exe tools\\taxonomy_query.py validate
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from avbook import taxonomy  # noqa: E402


def _types(n: int | None) -> list[int]:
    return [int(n)] if n is not None else sorted(taxonomy.PANELS)


def _find(keyword: str, only_type: int | None) -> list[dict]:
    kw = keyword.strip().lower()
    hits: list[dict] = []
    for t in _types(only_type):
        panel = taxonomy.panel(t)
        tname = panel["name"]
        for cat in panel["categories"]:
            for it in cat["items"]:
                text = f"{it.get('label', '')} {it.get('tag', '')}".lower()
                if kw and kw not in text:
                    continue
                kind = cat["kind"]
                if kind == "tag":
                    tid = f"t{t}:{it.get('value')}"
                    note = f"面板标签 {cat['param']} value={it.get('value')} → 规范名「{it.get('tag')}」"
                elif kind == "basic":
                    tid = ""
                    note = f"基本筛选 {cat['param']} value={it.get('value')} filter={it.get('filter')}"
                else:
                    tid = ""
                    note = f"{kind} {cat['param']} value={it.get('value')}"
                hits.append({"type": t, "type_name": tname, "kind": kind, "tag_id": tid,
                             "label": it.get("label"), "note": note})
    for t in _types(only_type):
        for raw, canon in sorted((taxonomy.ALIASES.get(t) or {}).items()):
            if kw and kw not in f"{raw} {canon}".lower():
                continue
            hits.append({"type": t, "type_name": taxonomy.panel(t)["name"], "kind": "alias",
                         "tag_id": "", "label": f"{raw} → {canon}",
                         "note": "别名（原始名 → 规范名）"})
    for cid, mp in sorted(taxonomy.CONCEPTS.items()):
        names = " ".join(str(v) for v in mp.values())
        if kw and kw not in f"{cid} {names}".lower():
            continue
        hits.append({"type": None, "type_name": "", "kind": "concept", "tag_id": "",
                     "label": cid, "note": "跨类型概念：" + "、".join(f"type{t}={v}" for t, v in sorted(mp.items()))})
    return hits


def _panel(t: int, kind: str | None) -> dict:
    panel = taxonomy.panel(t)
    cats = []
    for c in panel["categories"]:
        if kind and c["kind"] != kind:
            continue
        items = []
        for it in c["items"]:
            row = {"value": str(it.get("value", "")), "label": str(it.get("label", ""))}
            if c["kind"] == "tag":
                row["tag"] = str(it.get("tag", ""))
                row["tag_id"] = f"t{t}:{row['value']}"
            if c["kind"] == "basic":
                row["filter"] = str(it.get("filter", ""))
            items.append(row)
        cats.append({"param": c["param"], "label": c["label"], "kind": c["kind"], "items": items})
    return {"type": t, "name": panel["name"], "path": panel["path"], "categories": cats}


def _show(tag_id: str) -> dict:
    parsed = taxonomy.parse_tag_id(tag_id)
    if parsed is None:
        return {"tag_id": tag_id, "error": "不是合法 tag_id（应形如 t0:390 或 t0:名称）"}
    t, key = parsed
    out: dict = {"tag_id": tag_id, "type": t, "type_name": taxonomy.panel(t)["name"], "key": key}
    if key.isdigit():
        name = taxonomy.panel_tag_by_value(t, key)
        out["panel_name"] = name
        if name:
            out["canonical"] = taxonomy.canonical(t, name)
            out["label"] = taxonomy.label_for(t, name)
    else:
        canon = taxonomy.canonical(t, key)
        out["canonical"] = canon
        out["label"] = taxonomy.label_for(t, canon)
    if out.get("canonical"):
        out["concept"] = taxonomy.concept_of(t, out["canonical"])
    return out


def _print_rows(rows: list[dict], as_json: bool) -> None:
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    for r in rows:
        tid = f"[{r['tag_id']}] " if r.get("tag_id") else ""
        tname = f"type{r['type']}({r['type_name']}) " if r.get("type") is not None else ""
        print(f"{tname}{tid}{r.get('label', '')}  — {r.get('note', '')}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="只读查询 taxonomy TOML")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_find = sub.add_parser("find", help="按关键词搜索面板/别名/概念")
    p_find.add_argument("keyword")
    p_find.add_argument("--type", type=int, default=None, help="限定类别 0-4")
    p_find.add_argument("--json", action="store_true")
    p_panel = sub.add_parser("panel", help="列出某类别面板")
    p_panel.add_argument("type", type=int)
    p_panel.add_argument("--kind", choices=["basic", "year", "duration", "tag"], default=None)
    p_panel.add_argument("--json", action="store_true")
    p_show = sub.add_parser("show", help="解析 tag_id")
    p_show.add_argument("tag_id")
    p_show.add_argument("--json", action="store_true")
    p_val = sub.add_parser("validate", help="静态校验")
    p_val.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "find":
        rows = _find(args.keyword, args.type)
        _print_rows(rows, args.json)
        return 0
    if args.cmd == "panel":
        data = _panel(args.type, args.kind)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        print(f"type{data['type']} {data['name']}  path={data['path']}")
        for c in data["categories"]:
            print(f"  [{c['param']}] {c['label']} (kind={c['kind']}, {len(c['items'])} 项)")
            for it in c["items"]:
                extra = f" tag={it['tag']} tag_id={it['tag_id']}" if "tag" in it else ""
                extra += f" filter={it['filter']}" if "filter" in it else ""
                print(f"    value={it['value']} label={it['label']}{extra}")
        return 0
    if args.cmd == "show":
        data = _show(args.tag_id)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            for k, v in data.items():
                print(f"{k}: {v}")
        return 0 if "error" not in data else 1
    if args.cmd == "validate":
        errs = taxonomy.validate()
        if args.json:
            print(json.dumps({"ok": not errs, "errors": errs}, ensure_ascii=False, indent=2))
        else:
            print("OK taxonomy 静态校验通过" if not errs else "FAIL\n" + "\n".join(errs))
        return 0 if not errs else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
