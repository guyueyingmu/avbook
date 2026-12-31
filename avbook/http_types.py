"""HTTP 响应值对象：handler 只构造 HttpResponse，由 server 单一出口统一写出。

headers 使用元组序列而非 dict，允许同时下发多个 Set-Cookie（如 c10 与 lm 同时变更）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass(frozen=True)
class HttpResponse:
    status: int = 200
    body: bytes = b""
    content_type: str = "text/html; charset=utf-8"
    headers: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    cache_control: str = "no-store"

    @classmethod
    def html(cls, text: str, status: int = 200, cookies=(), headers=(),
             cache_control: str = "no-store") -> "HttpResponse":
        hdrs = tuple(headers) + tuple(("Set-Cookie", c) for c in (cookies or ()))
        return cls(status=status, body=text.encode("utf-8"),
                   content_type="text/html; charset=utf-8", headers=hdrs,
                   cache_control=cache_control)

    @classmethod
    def json(cls, obj, status: int = 200) -> "HttpResponse":
        raw = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        return cls(status=status, body=raw,
                   content_type="application/json; charset=utf-8")

    @classmethod
    def redirect(cls, location: str, cookies=()) -> "HttpResponse":
        hdrs = (("Location", location),) + tuple(("Set-Cookie", c) for c in (cookies or ()))
        return cls(status=302, body=b"", content_type="", headers=hdrs,
                   cache_control="no-store")
