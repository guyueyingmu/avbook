"""
筛选链接与标签链接生成（纯函数 + ViewContext 只读映射，直接消费 FilterSpec）。
"""
from __future__ import annotations

import urllib.parse
from dataclasses import replace

from avbook import filter_url, filtering, taxonomy

from .context import ViewContext, default_context
from .formatting import tags_path


def tag_href(tag: str, mtype=0, tag_id: "str | None" = None, ctx: "ViewContext | None" = None) -> str:
    """详情页标签胶囊链接：只在当前影片类别的面板里查 cN 参数；查不到走 /tags?tag=名称。"""
    if ctx is None:
        ctx = default_context()
    base = tags_path(mtype)
    try:
        t_int = int(mtype)
    except (TypeError, ValueError):
        t_int = None
    if t_int is not None:
        tid = tag_id or ctx.resolve_tag(t_int, tag)
        hit = ctx.panel_item(t_int, tid) if tid else None
        if hit:
            return f"{base}?{hit[0]}={urllib.parse.quote(str(hit[1]))}"
    return f"{base}?tag={urllib.parse.quote(tag)}"


def tag_display_label(tag: str, mtype=0, tag_id: "str | None" = None, ctx: "ViewContext | None" = None) -> str:
    """把本地库标签名映射为该类别筛选面板里的繁体显示名（找不到则原样返回）。"""
    if ctx is None:
        ctx = default_context()
    try:
        t_int = int(mtype)
    except (TypeError, ValueError):
        t_int = 0
    if tag_id:
        lbl = ctx.panel_label(t_int, tag_id)
        if lbl:
            return lbl
    canon = taxonomy.canonical(t_int, tag)
    for _param, _value, label, tg in taxonomy.tag_items(t_int):
        if tg == tag or tg == canon:
            return label
    return tag


def valid_flags(t_int) -> set:
    return taxonomy.valid_flags(t_int)


def panel_params(t_int) -> "set | None":
    if t_int is None:
        return None
    return taxonomy.panel_params(t_int)


def list_url(spec: filtering.FilterSpec, page=None, base=None, drop=None, lm=None,
             ctx: "ViewContext | None" = None) -> str:
    """生成列表页 URL（基于 FilterSpec，保留 spec.base；ex 输出规范 tag_id，旧版中文名解析仍兼容）。"""
    return filter_url.build_url(spec, page=page, base=base, drop=drop, lm=lm)


def _add_empty_param(url: str, name: str) -> str:
    """给 URL 追加一个显式空参数（如 c10=），用于区分「用户清空」与「未指定」。"""
    return url + ("&" if "?" in url else "?") + name + "="


def _basic_href(spec: filtering.FilterSpec, flag: str, remove: bool = False,
                ctx: "ViewContext | None" = None) -> str:
    vals = spec.basic_values()
    if remove:
        vals = [v for v in vals if v != flag]
    elif flag not in vals:
        vals.append(flag)
    vals = sorted(vals, key=lambda x: int(x) if str(x).isdigit() else 0)
    keys = []
    for v in vals:
        k = taxonomy.basic_filter_key(spec.mtype, v)
        if k and k not in keys:
            keys.append(k)
    href = list_url(replace(spec, basic_keys=tuple(keys)), page=1, ctx=ctx)
    if not vals:
        href = _add_empty_param(href, "c10")
    return href


def _cat_href(spec: filtering.FilterSpec, param: str, val: str,
              ctx: "ViewContext | None" = None) -> str:
    """分类标签多选（同 param 追加/移除）；年份(c11)/时长(c9) 单选切换。"""
    if param == "c9":
        new_dur = "" if spec.duration == val else val
        return list_url(replace(spec, duration=new_dur), page=1, ctx=ctx)
    if param == "c11":
        new_year = "" if spec.year == val else val
        return list_url(replace(spec, year=new_year), page=1, ctx=ctx)
    c: dict = {p: tuple(vs) for p, vs in spec.c_params.items() if vs}
    vals = list(c.get(param) or ())
    if val in vals:
        vals.remove(val)
    else:
        vals.append(val)
    if vals:
        c[param] = tuple(vals)
    else:
        c.pop(param, None)
    return list_url(replace(spec, c_params=c), page=1, ctx=ctx)


def _exclude_href(spec: filtering.FilterSpec, tag_name: str, remove: bool = False, base=None,
                  ctx: "ViewContext | None" = None, tag_id: "str | None" = None) -> str:
    """切换排除标签：优先按 tag_id 精确切换（避免名称含逗号或重名歧义），否则按名称解析。"""
    if ctx is None:
        ctx = default_context()
    if tag_id:
        new_spec = filter_url.exclude_tags(
            spec, [tag_id], remove=remove,
            resolve_panel_fn=ctx.resolve_panel, resolve_tag_fn=ctx.resolve_tag)
    else:
        new_spec = filter_url.toggle_exclude_name(spec, tag_name, remove=remove, ctx=ctx)
    return list_url(new_spec, page=1, base=base, ctx=ctx)
