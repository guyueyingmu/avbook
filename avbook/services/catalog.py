"""目录/列表/详情/清单/设置页用例编排：通过 AppContext 实例读写数据，返回强类型 ViewModel。

资源不存在抛 NotFoundError，由 server.py 统一映射为 HTML 404 页面（API 映射 JSON 404）。
"""
from __future__ import annotations

import logging
import re

from avbook import app as app_mod, filter_url, taxonomy, userdb
from avbook.db.listing import cursor_fingerprint
from avbook.filtering import SCOPES, SORTS, decode_cursor
from avbook.errors import NotFoundError
from avbook.filter_url import ListRoute
from avbook.services import tags as tag_svc
from avbook.services import theme as theme_svc
from avbook.views.context import ActorContextVM
from avbook.services.models import (
    CollectionPageVM, DetailPageVM, ListPageVM, ListsOverviewVM, SettingPageVM,
)

logger = logging.getLogger(__name__)

_MID_RE = re.compile(r"[A-Za-z0-9]{2,16}")


def resolve_list(path: str, args: dict, cookie_header: str = "",
                 app: "app_mod.AppContext | None" = None, raw_query: str = "") -> ListRoute:
    a = app_mod.resolve_app(app)
    return filter_url.resolve_list_request(
        path, args, tag_resolver=a.repo.catalog(), actor_primary_type_fn=a.repo.actor_primary_type,
        cookie_header=cookie_header or "", apply_cookie_defaults=True, raw_query=raw_query)


def build_list_view(rl: ListRoute, raw_args: dict, app: "app_mod.AppContext | None" = None) -> ListPageVM:
    """基于 ListRoute.spec 完成游标选择、尾页反取与列表数据查询，返回 ListPageVM。"""
    a = app_mod.resolve_app(app)
    repo, users = a.repo, a.users
    spec = rl.spec
    if spec is None:
        raise ValueError("ListRoute 缺少 spec")
    base = spec.effective_base
    search = rl.search
    args = raw_args or {}
    cookies = tuple(rl.set_cookies)
    per_page = repo.per_page

    actor = repo.get_actor(rl.actor_id) if rl.actor_id else None
    entity = None
    if rl.entity_kind in userdb.ENTITY_KINDS:
        eid = rl.eid
        name = repo.get_entity_name(rl.entity_kind, eid)
        try:
            favorited = users.is_entity_favorite(rl.entity_kind, eid)
        except Exception as exc:  # 用户库读取异常降级不收藏
            logger.warning("实体收藏状态读取失败 %s/%s: %s", rl.entity_kind, eid, exc)
            favorited = False
        entity = {"kind": rl.entity_kind, "id": eid, "name": name,
                  "label": rl.entity_label, "favorited": favorited}
    heading_override = (f"{rl.entity_label} {repo.get_entity_name(rl.entity_kind, rl.eid)}"
                        if entity else "")

    fp = cursor_fingerprint(spec)
    cursor = decode_cursor(args.get("cursor"))
    if cursor and (cursor.get("f") != fp or cursor.get("s") != spec.sort
                   or cursor.get("s") not in SORTS):
        cursor = None
    page = rl.page or 1
    if cursor is not None and str(args.get("page") or "").strip():
        try:
            if int(str(args.get("page")).strip()) != int(cursor["p"]):
                cursor = None
        except (TypeError, ValueError):
            pass
    known_total = None
    last_mode = str(args.get("lastpage") or "").strip().lower() not in ("", "0", "false")
    use_tail = False
    if cursor is not None:
        page = max(1, int(cursor["p"]))
    elif last_mode:
        known_total = repo.count_movies_cached(spec)
        if known_total is not None:
            last = max(1, (known_total + per_page - 1) // per_page)
            raw_page = str(args.get("page") or "").strip()
            page = min(max(1, page), last) if raw_page else last
            use_tail = True
    else:
        cached_total = repo.count_movies_peek(spec)
        if cached_total is not None:
            known_total = cached_total
            last = max(1, (cached_total + per_page - 1) // per_page)
            page = min(page, last)
            use_tail = True

    if actor:
        actor = dict(actor)
        try:
            actor["favorited"] = users.is_actor_favorite(actor.get("actor_id") or "")
        except Exception as exc:
            logger.warning("演员收藏状态读取失败 %s: %s", actor.get("actor_id"), exc)
            actor["favorited"] = False
    if cursor is not None:
        result = repo.query_movies(spec, page=page, cursor=cursor)
    else:
        result = repo.query_movies(spec, page=page, known_total=known_total, tail=use_tail)
    result["filter_fp"] = fp

    if search:
        scope_label = SCOPES.get(spec.scope, "影片")
        heading = f"{scope_label}搜寻：{spec.q}" if spec.q else "检索结果"
    elif actor:
        heading = "演员作品"
    elif heading_override:
        heading = heading_override
    else:
        heading = ""

    actor_ctx = None
    if actor and rl.actor_id:
        aid = rl.actor_id
        t_int = spec.mtype if spec.mtype is not None else 0
        tvals = list(spec.t_values)
        actor_ctx = ActorContextVM(
            label_counts=repo.actor_label_counts(aid, t_int),
            result_tag_counts=repo.actor_result_tag_counts(aid, tvals, t_int) if tvals else {},
            movie_count=repo.actor_movie_count(aid, t_int),
            type_counts=repo.actor_type_counts(aid),
        )
    return ListPageVM(spec=spec, result=result, base=base, actor=actor,
                      heading=heading, entity=entity, cookies=cookies, actor_ctx=actor_ctx)


def ltx_view(args: dict, app: "app_mod.AppContext | None" = None) -> dict:
    a = app_mod.resolve_app(app)
    try:
        page = int(args.get("page") or 1)
    except (TypeError, ValueError):
        page = 1
    page = max(1, page)
    return a.repo.query_ltx_candidates(page=page, since=args.get("since"))


def lists_overview_view(app: "app_mod.AppContext | None" = None) -> ListsOverviewVM:
    """清单总览：演员作品数与实体名称/作品数用批量 GROUP BY 查询（消除 N+1）。"""
    a = app_mod.resolve_app(app)
    repo, users = a.repo, a.users
    lists = users.lists_with_counts()
    counts = users.mark_counts()
    fav_rows = users.actor_favorites()
    fav_ids = [r["actor_id"] for r in fav_rows]
    fav_map = repo.get_actors_by_ids(fav_ids)
    fav_counts = repo.get_movie_counts(fav_ids) if fav_ids else {}
    fav_actors = []
    for aid in fav_ids:
        actor_row = fav_map.get(aid)
        if not actor_row:
            continue
        actor_row = dict(actor_row)
        actor_row["movie_count"] = fav_counts.get(aid, 0)
        fav_actors.append(actor_row)
    kind_labels = {v[0]: v[2] for v in filter_url.ENTITY_ROUTES.values() if v[0]}
    fav_entities = []
    for kind in userdb.ENTITY_KINDS:
        rows = users.entity_favorites(kind)
        eids = [row["entity_id"] for row in rows]
        info_map = repo.get_names_and_counts(kind, eids) if eids else {}
        items = []
        for eid in eids:
            info = info_map.get(eid) or {"name": eid, "movie_count": 0}
            items.append({"entity_id": eid, "name": info["name"],
                          "movie_count": info["movie_count"]})
        fav_entities.append({"kind": kind, "label": kind_labels.get(kind, kind),
                             "items": items})
    return ListsOverviewVM(lists=lists, counts=counts, fav_actors=fav_actors,
                           fav_entities=fav_entities)


def setting_view(app: "app_mod.AppContext | None" = None) -> SettingPageVM:
    a = app_mod.resolve_app(app)
    fav_items = a.users.get_favorite_tags()
    fav_cats = a.repo.favorite_tag_categories([it["tag_id"] for it in fav_items])
    return SettingPageVM(items=a.users.get_navbar_items(),
                         toolbar_items=a.users.get_toolbar_buttons(),
                         favorite_items=fav_items, favorite_categories=fav_cats,
                         theme=theme_svc.theme_payload(a))


def collection_view(key: str, args: dict, app: "app_mod.AppContext | None" = None) -> CollectionPageVM:
    """想看 / 看过 / 自定义清单集合页。不存在时抛 NotFoundError（→ HTML 404）。"""
    a = app_mod.resolve_app(app)
    repo, users = a.repo, a.users
    try:
        page = int(args.get("page") or 1)
    except (TypeError, ValueError):
        page = 1
    page = max(1, page)
    per_page = repo.per_page

    if key in ("want", "watched"):
        res = users.marked_page(key, page=page, per_page=per_page)
        if page > 1 and not res["ids"] and res["total"] > 0:
            last = max(1, (res["total"] + per_page - 1) // per_page)
            res = users.marked_page(key, page=last, per_page=per_page)
        movie_map = repo.get_movies_by_ids(res["ids"])
        items = [movie_map[i] for i in res["ids"] if i in movie_map]
        title = "想看" if key == "want" else "看过"
        return CollectionPageVM(kind=key, title=title, items=items, page=res["page"],
                                has_next=res["has_next"], total=res["total"],
                                base_path=f"/lists/{key}")

    if not re.fullmatch(r"\d{1,12}", key or ""):
        raise NotFoundError("清单不存在。", resource_id=key, title_prefix="找不到清单")
    lst = users.get_list(key)
    if not lst:
        raise NotFoundError("清单不存在。", resource_id=key, title_prefix="找不到清单")
    res = users.list_items_page(lst["id"], page=page, per_page=per_page)
    if page > 1 and not res["ids"] and res["total"] > 0:
        last = max(1, (res["total"] + per_page - 1) // per_page)
        res = users.list_items_page(lst["id"], page=last, per_page=per_page)
    movie_map = repo.get_movies_by_ids(res["ids"])
    items = [movie_map[i] for i in res["ids"] if i in movie_map]
    return CollectionPageVM(kind="custom", title=lst["name"], items=items, page=res["page"],
                            has_next=res["has_next"], total=res["total"],
                            base_path=f"/lists/{lst['id']}", list_meta=lst)


def _favorite_tag_edit_items(a: "app_mod.AppContext", mtype, eff_ids, base_ids) -> list:
    """详情页标签编辑弹窗顶部的「我喜欢的标签」候选项（仅当前影片类型且主库仍存在的标签）。"""
    try:
        t_int = int(mtype)
    except (TypeError, ValueError):
        t_int = 0
    eff, base = {str(x) for x in (eff_ids or ())}, {str(x) for x in (base_ids or ())}
    out: list = []
    for it in tag_svc.resolve_favorite_tags(a):
        parsed = taxonomy.parse_tag_id(it["tag_id"])
        if not parsed or parsed[0] != t_int:
            continue
        tid = it["tag_id"]
        out.append({
            "tag_id": tid,
            "label": it["tag_name"],
            "checked": tid in eff,
            "base": tid in base,
        })
    return out


def detail_view(mid: str, app: "app_mod.AppContext | None" = None) -> DetailPageVM:
    """详情页数据聚合。不存在或格式非法时抛 NotFoundError。"""
    a = app_mod.resolve_app(app)
    repo, users = a.repo, a.users
    mid = (mid or "").strip()
    if not _MID_RE.fullmatch(mid):
        raise NotFoundError("影片 ID 格式不正确。", resource_id=mid)
    movie = repo.get_movie(mid)
    if movie is None:
        raise NotFoundError("影片不在本地库。", resource_id=mid)
    _movie, mtags, tags_removed, base_tag_ids, _tag_ov = tag_svc.tag_view_for(mid, movie, app=a)
    tag_edit = {
        "movie_id": mid,
        "removed": tags_removed,
        "categories": repo.detail_tag_categories(
            movie.get("type"),
            [t["tag_id"] for t in mtags],
            base_tag_ids),
        "favorite_tags": _favorite_tag_edit_items(
            a, movie.get("type"), [t["tag_id"] for t in mtags], base_tag_ids),
    }
    actors = repo.get_actors(mid)
    magnets = repo.get_magnets(mid)
    previews = repo.get_preview_images(mid)
    play_sources = repo.get_play_sources(mid)

    magnet_source = (magnets[0].get("source") or "app") if magnets else "app"
    rel_actor, rel_relative = repo.get_related(mid, movie)

    try:
        user_mark = users.get_mark(mid)
        user_lists = users.movie_lists(mid)
    except Exception as exc:
        logger.warning("用户标记/清单读取失败 %s: %s", mid, exc)
        user_mark, user_lists = {}, []

    return DetailPageVM(mid=mid, data={
        "movie": movie, "tags": mtags, "tag_edit": tag_edit, "actors": actors,
        "magnets": magnets, "magnet_source": magnet_source,
        "preview_images": previews, "related_actor": rel_actor,
        "related_relative": rel_relative, "play_sources": play_sources,
        "mark": user_mark, "user_lists": user_lists,
    })


def status_view(app: "app_mod.AppContext | None" = None) -> dict:
    a = app_mod.resolve_app(app)
    return {"db": a.settings.db_path.name, "types": a.repo.type_counts()}
