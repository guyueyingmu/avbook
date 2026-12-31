#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""avbook/taxonomy.py —— 标签分类数据（面板 / 别名 / 跨类型概念）加载与校验。

数据源（单一事实来源，随仓库分发）：
  avbook/taxonomy/panels.toml    5 个类别的筛选面板（basic / year / duration / tag 四类）
  avbook/taxonomy/aliases.toml   按 type 的别名：原始 tag 名 → 规范名
  avbook/taxonomy/concepts.toml  跨类型概念：concept_id → {type: 该 type 的规范名}
                                 （只列规范名跨 type 不同的概念；同名概念按「同名即同概念」自动成立）

设计要点：
  - 展示库 schema v3 的标签身份 = (type, 目标站标签 id)，tag_id = 't{type}:{id}'；
    无原始 id 的本地标签回退 't{type}:{规范名}'（本模块的 tag_id() 仍用于该回退与工具拼接）；
  - 面板、别名、概念全部是数据，运行时只读；校验在加载/构建期做（validate()）。
"""
from __future__ import annotations
import tomllib
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

DIR = Path(__file__).resolve().parent / "taxonomy"

PANELS: Mapping = MappingProxyType({})  # int type -> {name, path, categories: [...]}（顶层只读映射）
ALIASES: dict = {}     # int type -> {raw_name: canonical_name}
CONCEPTS: dict = {}    # concept_id -> {int type: canonical_name}
_CONCEPT_OF: dict = {}  # (int type, canonical_name) -> concept_id（来自 concepts.toml 的显式覆盖）
_PANEL_TAG_BY_VALUE: dict = {}  # (int type, str 目标站标签值) -> 该 type 面板项的规范标签名
_BASIC_FILTER_BY_VALUE: dict = {}  # (int type, str value) -> str 语义 filter key
_BASIC_VALUE_BY_FILTER: dict = {}  # (int type, str 语义 filter key) -> str value

DURATION_MAP = {"lt-45": "lt45", "45-90": "45_90", "90-120": "90_120", "gt-120": "gt120"}

# 「基本」筛选（kind=basic）的语义 key 合法集合：SQL 只认语义 key，绝不依赖中文 label（繁简可自由改）
BASIC_FILTER_KEYS = frozenset({
    "playable", "cnsub_playable", "magnets", "cnsub",
    "preview_images", "preview_video", "ltx_playable", "single",
})


def _load() -> None:
    global PANELS, ALIASES, CONCEPTS, _CONCEPT_OF, _PANEL_TAG_BY_VALUE
    global _BASIC_FILTER_BY_VALUE, _BASIC_VALUE_BY_FILTER
    panels: dict = {}
    with (DIR / "panels.toml").open("rb") as fh:
        raw = tomllib.load(fh)
    for t_str, p in (raw.get("type") or {}).items():
        t = int(t_str)
        cats = []
        for cat in p.get("categories") or []:
            cats.append({
                "cid": int(cat.get("cid") or 0),
                "param": str(cat.get("param") or ""),
                "label": str(cat.get("label") or ""),
                "kind": str(cat.get("kind") or ""),
                "items": [dict(it) for it in (cat.get("items") or [])],
            })
        panels[t] = {"name": str(p.get("name") or ""), "path": str(p.get("path") or "/tags"),
                     "categories": cats}

    aliases: dict = {}
    with (DIR / "aliases.toml").open("rb") as fh:
        raw = tomllib.load(fh)
    for t_str, p in (raw.get("type") or {}).items():
        aliases[int(t_str)] = {str(k): str(v) for k, v in (p.get("alias") or {}).items()}

    concepts: dict = {}
    overrides: dict = {}
    with (DIR / "concepts.toml").open("rb") as fh:
        raw = tomllib.load(fh)
    for cid, mp in (raw.get("concept") or {}).items():
        m = {int(t_str): str(name) for t_str, name in (mp or {}).items()}
        concepts[str(cid)] = m
        for t, name in m.items():
            overrides[(t, name)] = str(cid)

    PANELS = MappingProxyType(panels)
    ALIASES, CONCEPTS, _CONCEPT_OF = aliases, concepts, overrides
    bf_val: dict = {}
    bf_key: dict = {}
    for t, p in panels.items():
        for c in p["categories"]:
            if c["kind"] != "basic":
                continue
            for it in c["items"]:
                fk = str(it.get("filter") or "").strip()
                if fk:
                    bf_val[(int(t), str(it["value"]))] = fk
                    bf_key[(int(t), fk)] = str(it["value"])
    _BASIC_FILTER_BY_VALUE = bf_val
    _BASIC_VALUE_BY_FILTER = bf_key
    by_value: dict = {}
    for t, p in panels.items():
        for c in p["categories"]:
            if c["kind"] != "tag":
                continue
            for it in c["items"]:
                by_value[(int(t), str(it["value"]))] = str(it["tag"])
    _PANEL_TAG_BY_VALUE = by_value


_load()


# --------------------------------------------------------------------------
# 查询接口
# --------------------------------------------------------------------------
def panels() -> Mapping:
    return PANELS


def panel(t) -> dict:
    """某类别的面板定义；非法/缺失时回退有码（type 0）。"""
    try:
        return PANELS[int(t)]
    except (KeyError, TypeError, ValueError):
        return PANELS[0]


def tag_id(t, name: str) -> str:
    return f"t{int(t)}:{name}"


def parse_tag_id(tag_id: str) -> "tuple[int, str] | None":
    s = str(tag_id or "")
    if not s.startswith("t") or ":" not in s:
        return None
    t_str, _, name = s.partition(":")
    if not t_str[1:].isdigit() or not name:
        return None
    return int(t_str[1:]), name


def canonical(t, raw_name) -> str:
    """该 type 下的规范名：命中别名则替换，否则原样返回。"""
    name = str(raw_name or "")
    if not name:
        return ""
    try:
        t_int = int(t)
    except (TypeError, ValueError):
        return name
    return (ALIASES.get(t_int) or {}).get(name, name)


def panel_params(t) -> set:
    """该类别面板里 kind=tag 的参数名集合（c0..c7）。"""
    return {c["param"] for c in panel(t)["categories"] if c["kind"] == "tag"}


def valid_flags(t) -> set:
    """该类别「基本」面板实际存在的 c10 标志位值；t=None 时返回并集。"""
    if t is None:
        out: set = set()
        for p in PANELS.values():
            for c in p["categories"]:
                if c["kind"] == "basic":
                    out |= {str(it["value"]) for it in c["items"]}
        return out
    out = set()
    for c in panel(t)["categories"]:
        if c["kind"] == "basic":
            out |= {str(it["value"]) for it in c["items"]}
    return out


def basic_label(t, flag: str) -> "str | None":
    """c10 标志位值 → 该类别下的标签名；t=None 时跨类别查找。"""
    flag = str(flag)
    if t is not None:
        for c in panel(t)["categories"]:
            if c["kind"] != "basic":
                continue
            for it in c["items"]:
                if str(it["value"]) == flag:
                    return str(it["label"])
    for p in PANELS.values():
        for c in p["categories"]:
            if c["kind"] != "basic":
                continue
            for it in c["items"]:
                if str(it["value"]) == flag:
                    return str(it["label"])
    return None


def tag_items(t):
    """遍历某类别面板里的标签项：yield (param, value, label, canonical_name)。"""
    for c in panel(t)["categories"]:
        if c["kind"] != "tag":
            continue
        for it in c["items"]:
            yield c["param"], str(it["value"]), str(it["label"]), str(it["tag"])


def basic_filter_key(t, value) -> "str | None":
    """按类别把 c10 URL 值解析为语义 filter key（如 'magnets'/'single'）；未知返回 None。"""
    try:
        t_int = int(t)
    except (TypeError, ValueError):
        return None
    return _BASIC_FILTER_BY_VALUE.get((t_int, str(value).strip()))


def basic_value_for_key(t, filter_key: str) -> "str | None":
    """按类别把语义 filter key 反查为面板 c10 URL 值；该类别无此项返回 None。"""
    try:
        t_int = int(t)
    except (TypeError, ValueError):
        return None
    return _BASIC_VALUE_BY_FILTER.get((t_int, str(filter_key)))


def panel_tag_by_value(t, value) -> "str | None":
    """目标站标签数值（原始 JSON tags[].id / 面板 cN=值）→ 该 type 面板项的规范标签名。

    原始 JSON 的 tags[].id 与目标站面板值一致，但爬虫的 tags[].name 偶尔是未翻译/误译名
    （如 id=330 的 name='业余地面商品' 实为 '素人作品'）；构建期优先按 id 取面板规范名作显示名，
    标签身份本身为 t{type}:{id}。"""
    try:
        t_int = int(t)
    except (TypeError, ValueError):
        return None
    return _PANEL_TAG_BY_VALUE.get((t_int, str(value).strip()))


def label_for(t, name: str) -> str:
    """标签规范名 → 该类别面板里的显示名（找不到原样返回）。"""
    for _param, _value, label, tag in tag_items(t):
        if tag == name:
            return label
    return name


def concept_of(t, name: str) -> str:
    """(type, 规范名) → concept_id：concepts.toml 有覆盖用覆盖，否则同名即同概念。"""
    return _CONCEPT_OF.get((int(t), str(name)), str(name))


def concept_members(concept_id: str) -> dict:
    """concept 的显式跨类型映射（仅 concepts.toml 里列出的类型；同名类型自动成立）。"""
    return dict(CONCEPTS.get(str(concept_id)) or {})


# --------------------------------------------------------------------------
# 校验（构建/自检脚本调用；静态检查，不依赖数据库）
# --------------------------------------------------------------------------
def validate() -> list:
    """返回问题列表（空列表表示通过）。"""
    errs: list = []
    for t, p in sorted(PANELS.items()):
        params = set()
        tag_names = set()
        tag_values = set()
        for c in p["categories"]:
            param, kind = c["param"], c["kind"]
            if param in params:
                errs.append(f"type{t}: 参数 {param} 重复")
            params.add(param)
            if kind not in ("basic", "year", "duration", "tag"):
                errs.append(f"type{t}:{param} 未知 kind {kind!r}")
            vals = set()
            for it in c["items"]:
                v = str(it.get("value", ""))
                if not v:
                    errs.append(f"type{t}:{param} 存在空 value")
                if v in vals:
                    errs.append(f"type{t}:{param} value={v} 重复")
                vals.add(v)
                if kind == "tag":
                    if v in tag_values:
                        errs.append(f"type{t}: 标签 value={v} 在面板中重复（id 映射要求同 type 内 value 唯一）")
                    tag_values.add(v)
                if not str(it.get("label", "")).strip():
                    errs.append(f"type{t}:{param} value={v} 缺 label")
                if kind == "tag":
                    tag = str(it.get("tag", "")).strip()
                    if not tag:
                        errs.append(f"type{t}:{param} value={v} 缺 tag")
                    elif tag in tag_names:
                        errs.append(f"type{t}: 标签 {tag!r} 重复出现")
                    else:
                        tag_names.add(tag)
                if kind == "basic":
                    fk = str(it.get("filter") or "").strip()
                    if fk not in BASIC_FILTER_KEYS:
                        errs.append(f"type{t}:{param} value={v} 非法或缺失 filter 语义 key: {fk!r}")
    for t, m in sorted(ALIASES.items()):
        for raw, canon in m.items():
            if not raw or not canon:
                errs.append(f"type{t}: 别名 {raw!r} -> {canon!r} 为空")
            elif raw == canon:
                errs.append(f"type{t}: 别名 {raw!r} 指向自身")
            elif canon in m:
                errs.append(f"type{t}: 别名链 {raw!r} -> {canon!r} -> {m[canon]!r}")
    for cid, mp in sorted(CONCEPTS.items()):
        if not cid:
            errs.append("concept 空 id")
        for t, name in mp.items():
            if t not in PANELS:
                errs.append(f"concept {cid}: 未知 type {t}")
            if not name:
                errs.append(f"concept {cid}: type{t} 空名")
    return errs
