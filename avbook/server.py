#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""avbook/server.py —— 本地媒体库展示站 HTTP 适配层（stdlib ThreadingHTTPServer）。

只负责 HTTP 协议解析、Cookie/响应头、静态资源与状态码映射；业务用例全部由 services/ 提供。
所有 handler 返回 HttpResponse，由 _handle 单一出口 _send_response 写出（支持多 Set-Cookie）。
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
if __package__ in (None, "") and str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from avbook import app as app_mod, config, images, paths
from avbook.errors import ConflictError, NotFoundError, ValidationError
from avbook.http_types import HttpResponse
from avbook.services import catalog, library as library_svc, presenter, tags as tag_svc
from avbook.services import theme as theme_svc
from avbook.views import detail_page as _vdetail
from avbook.views import list_page as _vlist
from avbook.views import lists_page as _vlists
from avbook.views import settings_page as _vsetting

STATIC_DIR = paths.STATIC_DIR

logger = logging.getLogger(__name__)

MIME = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".map": "application/json",
}
QUIET_PATHS = ("/img", "/static", "/favicon.ico", "/theme.css")

# --------------------------------------------------------------------------
# 声明式 API 路由表：path -> {method: service_fn(app, body, args) -> 内层 data}
# --------------------------------------------------------------------------
API_ROUTES: dict[str, dict[str, Callable[..., object]]] = {
    "/api/mark": {
        "GET": library_svc.mark_get,
        "POST": library_svc.mark_set,
    },
    "/api/movie_tags": {
        "GET": lambda app, b, a: tag_svc.movie_tags_payload(a.get("id", ""), app=app),
    },
    "/api/movie_tags/save": {
        "POST": lambda app, b, a: tag_svc.save_movie_tags(b.get("id", ""), b.get("add"), b.get("remove"), app=app),
    },
    "/api/movie_tags/reset": {
        "POST": lambda app, b, a: tag_svc.reset_movie_tags(b.get("id", ""), app=app),
    },
    "/api/actor_favorite": {
        "GET": library_svc.actor_favorite_get,
        "POST": library_svc.actor_favorite_set,
    },
    "/api/entity_favorite": {
        "GET": library_svc.entity_favorite_get,
        "POST": library_svc.entity_favorite_set,
    },
    "/api/settings/navbar": {
        "GET": library_svc.navbar_get,
    },
    "/api/settings/navbar/save": {
        "POST": library_svc.navbar_save,
    },
    "/api/settings/toolbar": {
        "GET": library_svc.toolbar_get,
    },
    "/api/settings/toolbar/save": {
        "POST": library_svc.toolbar_save,
    },
    "/api/settings/favorite_tags": {
        "GET": library_svc.favorite_tags_get,
    },
    "/api/settings/favorite_tags/save": {
        "POST": library_svc.favorite_tags_save,
    },
    "/api/settings/theme": {
        "GET": theme_svc.theme_get,
    },
    "/api/settings/theme/save": {
        "POST": theme_svc.theme_save,
    },
    "/api/settings/theme/reset": {
        "POST": theme_svc.theme_reset,
    },
    "/api/lists": {
        "GET": library_svc.lists_index,
    },
    "/api/lists/create": {
        "POST": library_svc.list_create,
    },
    "/api/lists/toggle": {
        "POST": library_svc.list_toggle_item,
    },
    "/api/lists/rename": {
        "POST": library_svc.list_rename,
    },
    "/api/lists/delete": {
        "POST": library_svc.list_delete,
    },
}


class Handler(BaseHTTPRequestHandler):
    server_version = "Avbook/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def app(self) -> app_mod.AppContext:
        return self.server.app  # type: ignore[attr-defined]

    # ---------------- 单一出口写出 ----------------
    def _send_response(self, resp: HttpResponse, head_only: bool = False) -> None:
        self.send_response(resp.status)
        if resp.content_type:
            self.send_header("Content-Type", resp.content_type)
        self.send_header("Content-Length", str(len(resp.body)))
        self.send_header("Cache-Control", resp.cache_control)
        for k, v in resp.headers:
            self.send_header(k, v)
        self.end_headers()
        if not head_only and resp.body:
            try:
                self.wfile.write(resp.body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def log_message(self, fmt, *args):  # noqa: A003
        try:
            path = self.path.split("?")[0]
            if any(path.startswith(p) for p in QUIET_PATHS):
                return
            sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))
        except (ValueError, TypeError):
            pass

    def handle(self):
        # 浏览器预热/空闲 keep-alive 连接被客户端中止或重置时静默忽略（尚未读到请求行）
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True

    # ---------------- HTTP 方法入口 ----------------
    def do_GET(self):  # noqa: N802
        with app_mod.use_app(self.app), self.app.repo.session():
            self._handle(False)

    def do_HEAD(self):  # noqa: N802
        with app_mod.use_app(self.app), self.app.repo.session():
            self._handle(True)

    def _check_post_guard(self) -> "HttpResponse | None":
        """跨站写请求防护：同源校验 + 强制 JSON Content-Type。

        跨站页面用表单或 text/plain fetch 可以发出「简单请求」绕过 CORS 预检，
        若服务端不校验 Origin/Content-Type，攻击页面就能借本机浏览器改动用户库。
        """
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            parts = urllib.parse.urlsplit(origin)
            host = (self.headers.get("Host") or "").strip().lower()
            if origin == "null" or parts.netloc.lower() != host:
                return HttpResponse.json({"ok": False, "error": "跨站请求被拒绝"}, status=403)
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site and site not in ("same-origin", "none"):
            return HttpResponse.json({"ok": False, "error": "跨站请求被拒绝"}, status=403)
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if ctype != "application/json" and (ctype or length > 0):
            return HttpResponse.json(
                {"ok": False, "error": "Content-Type 必须是 application/json"}, status=415)
        return None

    def do_POST(self):  # noqa: N802
        with app_mod.use_app(self.app), self.app.repo.session():
            try:
                parsed = urllib.parse.urlsplit(self.path)
                path = urllib.parse.unquote(parsed.path or "/")
                if not path.startswith("/api/"):
                    resp = HttpResponse.json({"ok": False, "error": "Not Found"}, status=404)
                else:
                    guarded = self._check_post_guard()
                    if guarded is not None:
                        resp = guarded
                    else:
                        try:
                            body = self._read_json()
                        except ValidationError as exc:
                            self.close_connection = True
                            resp = HttpResponse.json({"ok": False, "error": str(exc)}, status=400)
                        else:
                            resp = self._handle_api(path, body, {}, method="POST")
            except Exception:  # noqa: BLE001
                logger.exception("POST %s 处理失败", self.path)
                resp = HttpResponse.json({"ok": False, "error": "服务器内部错误"}, status=500)
            try:
                self._send_response(resp, head_only=False)
            except OSError:
                pass

    def _read_json(self) -> dict:
        """读取并解析 JSON 请求体（限制 64KB）。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            raise ValidationError("Content-Length 不正确")
        if length < 0 or length > 64 * 1024:
            raise ValidationError("请求体过大")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ValidationError("JSON 格式不正确")
        if not isinstance(data, dict):
            raise ValidationError("JSON 必须是对象")
        return data

    def _handle_api(self, path: str, body: "dict | None" = None, args: "dict | None" = None,
                    method: str = "GET") -> HttpResponse:
        methods = API_ROUTES.get(path)
        if not methods:
            return HttpResponse.json({"ok": False, "error": "接口不存在"}, status=404)
        fn = methods.get(method)
        if fn is None:
            return HttpResponse.json({"ok": False, "error": "不支援的请求方法"}, status=405)
        try:
            data = fn(self.app, body or {}, args or {})
            return HttpResponse.json({"ok": True, "data": data})
        except NotFoundError as exc:
            msg = str(exc.message or "找不到资源")
            return HttpResponse.json({"ok": False, "error": msg}, status=404)
        except ConflictError as exc:
            return HttpResponse.json({"ok": False, "error": str(exc.message or exc)}, status=409)
        except ValidationError as exc:
            return HttpResponse.json({"ok": False, "error": str(exc.message or exc)}, status=400)
        except Exception:  # noqa: BLE001 - GET/POST 统一返回 JSON 500，不泄漏内部异常
            logger.exception("%s %s 处理失败", method, path)
            return HttpResponse.json({"ok": False, "error": "服务器内部错误"}, status=500)

    # ---------------- 页面路由与统一分发 ----------------
    def _handle(self, head_only: bool) -> None:
        try:
            resp = self._dispatch()
        except NotFoundError as exc:
            ctx = presenter.build_view_context(self.app)
            resp = HttpResponse.html(
                _vlist.not_found_page(exc.resource_id, exc.message, exc.title_prefix, ctx=ctx),
                status=404)
        except Exception:  # noqa: BLE001
            logger.exception("GET %s 处理失败", self.path)
            resp = HttpResponse.html(
                "<h1>500 Internal Server Error</h1>"
                "<p>服务器内部错误，请查看服务端日志。</p>", status=500)
        self._send_response(resp, head_only=head_only)

    def _dispatch(self) -> HttpResponse:
        parsed = urllib.parse.urlsplit(self.path)
        raw_query = parsed.query or ""
        path = urllib.parse.unquote(parsed.path or "/")
        qs = urllib.parse.parse_qs(raw_query, keep_blank_values=True)
        args = {k: v[-1] for k, v in qs.items()}

        if path.startswith("/api/") and path != "/api/status":
            return self._handle_api(path, {}, args, method="GET")

        rl = catalog.resolve_list(path, args, cookie_header=self.headers.get("Cookie") or "",
                                  app=self.app, raw_query=raw_query)
        if rl.redirect:
            return HttpResponse.redirect(rl.redirect)
        if rl.matched and rl.spec is not None:
            return self._serve_list_rl(rl, args)
        if rl.reason == "unknown_tags_kind":
            ctx = presenter.build_view_context(self.app)
            return HttpResponse.html(_vlist.not_found_page(path, "页面不存在。", ctx=ctx), status=404)

        for mth, pattern, fn in PAGE_ROUTES:
            if mth != "GET":
                continue
            m = pattern.fullmatch(path)
            if m:
                return fn(self, m, args)

        ctx = presenter.build_view_context(self.app)
        return HttpResponse.html(_vlist.not_found_page(path, "页面不存在。", ctx=ctx), status=404)

    def _serve_list_rl(self, rl, args: dict) -> HttpResponse:
        vm = catalog.build_list_view(rl, args, app=self.app)
        html = _vlist.list_page(vm.spec, vm.result, base=vm.base, actor=vm.actor,
                                search_heading=vm.heading, entity=vm.entity,
                                ctx=presenter.build_view_context(self.app),
                                actor_ctx=vm.actor_ctx)
        return HttpResponse.html(html, cookies=vm.cookies)

    # ---------------- 各页面端点（返回 HttpResponse） ----------------
    def _ep_detail(self, m, args: dict) -> HttpResponse:
        vm = catalog.detail_view(m.group("mid"), app=self.app)
        ctx = presenter.build_view_context(self.app)
        return HttpResponse.html(_vdetail.detail_page(vm.mid, vm.data, ctx=ctx))

    def _ep_lists(self, m, args: dict) -> HttpResponse:
        vm = catalog.lists_overview_view(app=self.app)
        html = _vlists.lists_page(vm.lists, vm.counts, vm.fav_actors, vm.fav_entities,
                                  ctx=presenter.build_view_context(self.app))
        return HttpResponse.html(html)

    def _ep_collection(self, m, args: dict) -> HttpResponse:
        key = m.group("key").strip("/")
        if not key:
            return HttpResponse.redirect("/lists")
        vm = catalog.collection_view(key, args, app=self.app)
        html = _vlists.collection_page(ctx=presenter.build_view_context(self.app), **vm.to_kwargs())
        return HttpResponse.html(html)

    def _ep_ltx(self, m, args: dict) -> HttpResponse:
        result = catalog.ltx_view(args, app=self.app)
        html = _vlist.ltx_page(result, ctx=presenter.build_view_context(self.app))
        return HttpResponse.html(html)

    def _ep_setting(self, m, args: dict) -> HttpResponse:
        vm = catalog.setting_view(app=self.app)
        html = _vsetting.setting_page(vm.items, vm.toolbar_items, vm.favorite_items,
                                      vm.favorite_categories, theme=vm.theme,
                                      ctx=presenter.build_view_context(self.app))
        return HttpResponse.html(html)

    def _ep_image(self, m, args: dict) -> HttpResponse:
        data, ct = images.fetch_image(args.get("u", ""), cache_dir=self.app.settings.img_cache_dir)
        # 失败占位图不可长缓存：服务端负缓存只有 120s，若让浏览器把占位图缓存 7 天，
        # 一次网络抖动就会让这张封面长期显示「暂无图片」。
        cache = "no-store" if images.is_placeholder(data, ct) else "public, max-age=604800"
        return HttpResponse(status=200, body=data, content_type=ct, cache_control=cache)

    def _ep_theme_css(self, m, args: dict) -> HttpResponse:
        override = theme_svc.safe_theme_override(self.app.users)
        body = config.theme_css(self.app.settings.config_path, override).encode("utf-8")
        return HttpResponse(status=200, body=body, content_type="text/css; charset=utf-8",
                            cache_control="no-cache")

    def _ep_static(self, m, args: dict) -> HttpResponse:
        name = m.group("name")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", name or ""):
            return HttpResponse(status=404, body=b"not found",
                                content_type="text/plain; charset=utf-8")
        fp = STATIC_DIR / name
        if not fp.is_file():
            return HttpResponse(status=404, body=b"not found",
                                content_type="text/plain; charset=utf-8")
        ctype = MIME.get(fp.suffix.lower(), "application/octet-stream")
        return HttpResponse(status=200, body=fp.read_bytes(), content_type=ctype,
                            cache_control="no-cache")

    def _ep_favicon(self, m, args: dict) -> HttpResponse:
        fp = STATIC_DIR / "favicon.ico"
        if fp.is_file():
            return HttpResponse(status=200, body=fp.read_bytes(), content_type="image/x-icon",
                                cache_control="public, max-age=86400")
        return HttpResponse(status=204, body=b"", content_type="image/x-icon",
                            cache_control="public, max-age=86400")

    def _ep_status(self, m, args: dict) -> HttpResponse:
        return HttpResponse.json(catalog.status_view(app=self.app))


PAGE_ROUTES = [
    ("GET", re.compile(r"/v/(?P<mid>[^/]+)/?"), Handler._ep_detail),
    ("GET", re.compile(r"/lists"), Handler._ep_lists),
    ("GET", re.compile(r"/lists/(?P<key>.+)"), Handler._ep_collection),
    ("GET", re.compile(r"/ltx"), Handler._ep_ltx),
    ("GET", re.compile(r"/setting"), Handler._ep_setting),
    ("GET", re.compile(r"/img"), Handler._ep_image),
    ("GET", re.compile(r"/theme\.css"), Handler._ep_theme_css),
    ("GET", re.compile(r"/static/(?P<name>[^/]+)"), Handler._ep_static),
    ("GET", re.compile(r"/favicon\.ico"), Handler._ep_favicon),
    ("GET", re.compile(r"/api/status"), Handler._ep_status),
]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, app: app_mod.AppContext, handler_class=Handler):
        self.app = app
        super().__init__(server_address, handler_class)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="JavDB 本地数据展示站")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    ap.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    ap.add_argument("--db", default="", help="javdb.db 路径（默认 <data-dir>/javdb.db）")
    ap.add_argument("--user-db", default="", help="javdb_user.db 路径（默认 <data-dir>/javdb_user.db）")
    ap.add_argument("--data-dir", default="",
                    help="数据目录（默认项目根 data/，已安装包运行时默认 ./data；也可用环境变量 JAVDB_SITE_DATA）")
    args = ap.parse_args(argv)

    settings = config.Settings.resolve(
        data_dir=args.data_dir or None, db_path=args.db or None,
        user_db_path=args.user_db or None)
    if not settings.db_path.exists():
        print(f"找不到数据库：{settings.db_path}", file=sys.stderr)
        return 2

    app = app_mod.AppContext(settings)
    app.users.ensure_schema()
    app.users.checkpoint()  # 上次被强杀可能残留 WAL，启动时合并回主文件
    normalized = app.normalize_user_overrides()
    if normalized:
        print(f"[用户库] 已规范化 {normalized} 部影片的历史旧格式标签覆盖 tag_id（已自动备份）")

    httpd = Server((args.host, args.port), app)
    print("JavDB 本地数据展示站已启动（独立站，主库严格只读）")
    print(f"  本地库 : {settings.db_path}")
    print(f"  用户库 : {settings.user_db_path}")
    print("  标签覆盖: 存用户库并实时叠加（主库严格只读）")
    print(f"  图片缓存: {settings.img_cache_dir}")
    print(f"  监听   : http://{args.host}:{args.port}/")
    print("  Ctrl+C 停止")
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
        app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
