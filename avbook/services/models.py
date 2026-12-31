"""页面 ViewModel 强类型定义（不可变 dataclass）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from avbook.filtering import FilterSpec
from avbook.views.context import ActorContextVM


@dataclass(frozen=True)
class ListPageVM:
    spec: FilterSpec
    result: dict
    base: str = ""
    actor: dict | None = None
    heading: str = ""
    entity: dict | None = None
    cookies: tuple[str, ...] = ()
    actor_ctx: "ActorContextVM | None" = None


@dataclass(frozen=True)
class DetailPageVM:
    mid: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ListsOverviewVM:
    lists: list
    counts: dict
    fav_actors: list
    fav_entities: list


@dataclass(frozen=True)
class CollectionPageVM:
    kind: str
    title: str
    items: list
    page: int
    has_next: bool
    total: int
    base_path: str
    list_meta: "dict | None" = None

    def to_kwargs(self) -> dict:
        kw = dict(kind=self.kind, title=self.title, items=self.items, page=self.page,
                  has_next=self.has_next, total=self.total, base_path=self.base_path)
        if self.list_meta is not None:
            kw["list_meta"] = self.list_meta
        return kw


@dataclass(frozen=True)
class SettingPageVM:
    items: list
    toolbar_items: list
    favorite_items: list
    favorite_categories: list
    theme: "dict | None" = None
