"""标签覆盖与收藏标签用例：只写用户库覆盖表，查询侧通过覆盖快照实时叠加，主库严格只读。

通过抛出 NotFoundError（404）与 ValidationError（400）领域异常交由 HTTP 层映射。
"""
from __future__ import annotations
import logging
import re
from avbook import app as app_mod, taxonomy
from avbook.errors import NotFoundError, ValidationError

logger = logging.getLogger(__name__)

_MID_RE = re.compile(r"[A-Za-z0-9]{2,16}")


def _check_mid(mid) -> str:
    mid = (mid or "").strip()
    if not _MID_RE.fullmatch(mid):
        raise ValidationError("影片 ID 格式不正确")
    return mid


def resolve_favorite_tags(app: "app_mod.AppContext | None" = None) -> list[dict]:
    """「我喜欢的标签」按当前主库词表解析：返回 [{tag_id, tag_name}]（仅保留主库仍存在的标签）。

    用户库保存的 tag_id 在主库重建后可能失效，此时按保存的 tag_name 回退重解析；
    详情页标签编辑弹窗与列表页红色高亮共用此结果，保证两处口径一致。
    """
    a = app_mod.resolve_app(app)
    try:
        items = a.users.get_favorite_tags()
    except Exception as exc:  # noqa: BLE001 - 用户库读取异常降级为空列表
        logger.warning("读取喜欢的标签失败: %s", exc)
        return []
    if not items:
        return []
    id_to_name = a.repo.catalog().tag_id_to_name()
    out: list[dict] = []
    seen: set[str] = set()
    for it in items:
        raw_tid = str(it.get("tag_id") or "").strip()
        if not raw_tid:
            continue
        tid = raw_tid
        if tid not in id_to_name:
            parsed = taxonomy.parse_tag_id(raw_tid)
            if not parsed:
                continue
            nm = str(it.get("tag_name") or "") or parsed[1]
            tid = a.repo.catalog().resolve_tag_id(parsed[0], nm) or ""
        if not tid or tid in seen or tid not in id_to_name:
            continue
        seen.add(tid)
        out.append({"tag_id": tid, "tag_name": id_to_name.get(tid) or str(it.get("tag_name") or "")})
    return out


def tag_view_for(mid: str, movie: "dict | None" = None, app: "app_mod.AppContext | None" = None):
    """读取影片有效标签与用户覆盖（与列表筛选共用同一覆盖快照）。"""
    a = app_mod.resolve_app(app)
    repo = a.repo
    with repo.session():
        if movie is None:
            movie = repo.get_movie(mid)
        if movie is None:
            raise NotFoundError("影片不在本地库")
        base_rows = repo.get_base_tag_rows(mid)
        add_set, rm_set = repo.overrides().add_remove_for(mid)
        ov = {"add": sorted(add_set), "remove": sorted(rm_set), "items": []}
        tags, removed, base_ids = repo.tag_view(base_rows, ov)
    return movie, tags, removed, base_ids, ov


def movie_tags_payload(mid: str, app: "app_mod.AppContext | None" = None) -> dict:
    """详情页标签编辑数据：有效标签、已移除标签、分类面板候选及选中状态。"""
    a = app_mod.resolve_app(app)
    mid = _check_mid(mid)
    _movie, mtags, removed, base_ids, ov = tag_view_for(mid, app=a)
    return {
        "id": mid,
        "tags": mtags,
        "removed": removed,
        "override_count": len(ov.get("add") or []) + len(ov.get("remove") or []),
        "categories": a.repo.detail_tag_categories(
            _movie.get("type"),
            [t["tag_id"] for t in mtags],
            base_ids),
    }


def _tag_id_list(value, field: str) -> list:
    if value is None:
        return []
    if isinstance(value, (str, int)):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise ValidationError(f"{field} 必须是数组")
    out: list = []
    for x in value:
        tid = str(x or "").strip()
        if tid and tid not in out:
            out.append(tid)
    return out


def save_movie_tags(mid: str, add_ids, remove_ids, app: "app_mod.AppContext | None" = None) -> dict:
    """保存标签增删：只写用户库覆盖表（单事务），查询侧按版本自动叠加，不写主库。"""
    a = app_mod.resolve_app(app)
    mid = _check_mid(mid)
    _movie, _tags, _removed, base_ids, _ov = tag_view_for(mid, app=a)
    adds = _tag_id_list(add_ids, "add")
    removes = _tag_id_list(remove_ids, "remove")
    names = a.repo.catalog().tag_id_to_name()
    for tid in adds + removes:
        if tid not in names:
            raise ValidationError(f"标签不存在：{tid}")
    tag_names = {tid: names.get(tid, "") for tid in adds + removes}
    a.users.apply_movie_tag_overrides(mid, adds, removes, base_ids, tag_names=tag_names)
    data = movie_tags_payload(mid, app=a)
    data["stored_in"] = "user_db"
    return data


def reset_movie_tags(mid: str, app: "app_mod.AppContext | None" = None) -> dict:
    """重置标签：删除用户库覆盖行，立即恢复主库原始基座标签。"""
    a = app_mod.resolve_app(app)
    mid = _check_mid(mid)
    tag_view_for(mid, app=a)  # 校验影片存在
    a.users.reset_movie_tag_overrides(mid)
    data = movie_tags_payload(mid, app=a)
    data["stored_in"] = "user_db"
    return data


def save_favorite_tags(body: dict, app: "app_mod.AppContext | None" = None) -> list:
    """保存「我喜欢的标签」：请求体传 tag_ids（或 items）；按主库现有标签校验并补标签名。"""
    a = app_mod.resolve_app(app)
    raw = body.get("tag_ids")
    if raw is None:
        raw = body.get("items")
    if raw is None:
        raw = []
    if not isinstance(raw, (list, tuple)):
        raise ValidationError("tag_ids 必须是数组")
    names = a.repo.catalog().tag_id_to_name()
    out = []
    seen = set()
    for x in raw:
        tid = str((x.get("tag_id") if isinstance(x, dict) else x) or "").strip()
        if not tid or tid in seen:
            continue
        if tid not in names:
            raise ValidationError(f"标签不存在：{tid}")
        seen.add(tid)
        out.append({"tag_id": tid, "tag_name": names.get(tid, "")})
    return a.users.save_favorite_tags(out)
