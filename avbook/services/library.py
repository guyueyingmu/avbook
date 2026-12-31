"""个人库与站点设置用例（标记、清单、演员/实体收藏、导航栏/工具栏/喜欢的标签）：封装 UserStore 调用。

签名统一为 (app, body, args) -> dict，供 API_ROUTES 直接绑定；领域异常由 userdb 抛出。
"""
from __future__ import annotations

from avbook.app import AppContext
from avbook.services import tags as tag_svc


def mark_get(app: AppContext, body: dict, args: dict) -> dict:
    users = app.users
    mid = args.get("id", "")
    data = users.get_mark(mid)
    data["lists"] = users.movie_lists(mid)
    return data


def mark_set(app: AppContext, body: dict, args: dict) -> dict:
    return app.users.set_mark(body.get("id", ""), body.get("action", ""), body.get("value"))


def actor_favorite_get(app: AppContext, body: dict, args: dict) -> dict:
    aid = args.get("id", "")
    return {"actor_id": aid, "favorited": app.users.is_actor_favorite(aid)}


def actor_favorite_set(app: AppContext, body: dict, args: dict) -> dict:
    return app.users.set_actor_favorite(body.get("actor_id", ""), body.get("value"))


def entity_favorite_get(app: AppContext, body: dict, args: dict) -> dict:
    kind, eid = args.get("kind", ""), args.get("id", "")
    return {"kind": kind, "entity_id": eid,
            "favorited": app.users.is_entity_favorite(kind, eid)}


def entity_favorite_set(app: AppContext, body: dict, args: dict) -> dict:
    return app.users.set_entity_favorite(
        body.get("kind", ""), body.get("entity_id", ""), body.get("value"))


def lists_index(app: AppContext, body: dict, args: dict) -> dict:
    return {"lists": app.users.lists_with_counts()}


def list_create(app: AppContext, body: dict, args: dict) -> dict:
    return app.users.create_list(body.get("name", ""))


def list_toggle_item(app: AppContext, body: dict, args: dict) -> dict:
    users = app.users
    mid = body.get("id", "")
    res = users.toggle_list_item(mid, body.get("list_id"), body.get("add"))
    res["lists"] = users.movie_lists(mid)
    return res


def list_rename(app: AppContext, body: dict, args: dict) -> dict:
    return app.users.rename_list(body.get("list_id"), body.get("name", ""))


def list_delete(app: AppContext, body: dict, args: dict) -> dict:
    return app.users.delete_list(body.get("list_id"))


# ======================== 站点设置（导航栏 / 工具栏 / 我喜欢的标签） ========================
def navbar_get(app: AppContext, body: dict, args: dict) -> dict:
    return {"items": app.users.get_navbar_items()}


def navbar_save(app: AppContext, body: dict, args: dict) -> dict:
    return {"items": app.users.save_navbar_items(body.get("items"))}


def toolbar_get(app: AppContext, body: dict, args: dict) -> dict:
    return {"items": app.users.get_toolbar_buttons()}


def toolbar_save(app: AppContext, body: dict, args: dict) -> dict:
    return {"items": app.users.save_toolbar_buttons(body.get("items"))}


def favorite_tags_get(app: AppContext, body: dict, args: dict) -> dict:
    return {"items": app.users.get_favorite_tags()}


def favorite_tags_save(app: AppContext, body: dict, args: dict) -> dict:
    return {"items": tag_svc.save_favorite_tags(body, app=app)}
