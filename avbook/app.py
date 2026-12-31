"""AppContext：一次站点运行（或一个独立测试用例）的应用上下文实例。

聚合 Settings / CatalogRepo / UserStore，通过 ContextVar 在请求内传递供兼容层过渡使用；
新代码优先显式传递 AppContext 实例。
"""
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
import atexit
import logging
import threading

from avbook import config as app_config, tags_overlay
from avbook.userdb import UserStore
from avbook.db.repo import CatalogRepo

logger = logging.getLogger(__name__)

_CURRENT_APP: ContextVar = ContextVar("avbook_current_app", default=None)


class AppContext:
    """绑定一份不可变 Settings 的应用实例（repo 与 users 各自持有独立连接与缓存）。"""

    def __init__(self, settings: app_config.Settings) -> None:
        self.settings = settings
        self.users = UserStore(settings.user_db_path)
        self.repo = CatalogRepo(settings.db_path, per_page=settings.per_page, user_store=self.users)

    @property
    def target_base(self) -> str:
        return self.settings.effective_target_base()

    def normalize_user_overrides(self) -> int:
        """非破坏式规范化用户覆盖 tag_id（写前自动备份，解析失败原样保留）。"""
        def _run():
            try:
                con = self.repo._active_connection()
                cat = self.repo.catalog()
                movie_types = {str(r[0]): r[1] for r in con.execute("SELECT id, type FROM movies").fetchall()}
            except Exception as exc:
                logger.error("主库标签词表读取失败，已跳过覆盖规范化: %s", exc)
                return 0
            return tags_overlay.normalize_user_overrides(self.users, cat, movie_types)
        with self.repo.session():
            return _run()

    def close(self) -> None:
        self.users.close()


@contextmanager
def use_app(app: AppContext):
    token = _CURRENT_APP.set(app)
    try:
        yield app
    finally:
        _CURRENT_APP.reset(token)


def current_app() -> "AppContext | None":
    return _CURRENT_APP.get()


_FALLBACK_INIT_LOCK = threading.Lock()
_FALLBACK_APP: "AppContext | None" = None
_FALLBACK_ENABLED = True


def set_fallback_enabled(enabled: bool) -> bool:
    """开关离线兜底 AppContext，返回旧值。

    测试在 setUp 中关闭，避免漏传 app 时静默落到真实 data/ 目录；离线脚本保持开启。
    """
    global _FALLBACK_ENABLED
    old = _FALLBACK_ENABLED
    _FALLBACK_ENABLED = bool(enabled)
    return old


def _close_fallback_app() -> None:
    global _FALLBACK_APP
    with _FALLBACK_INIT_LOCK:
        app, _FALLBACK_APP = _FALLBACK_APP, None
    if app is not None:
        try:
            app.close()
        except Exception:  # noqa: BLE001 - 进程退出阶段尽力而为
            pass


atexit.register(_close_fallback_app)


def resolve_app(app: "AppContext | None" = None) -> AppContext:
    """解析当前 AppContext：显式传入 > 请求 ContextVar > 离线兜底默认实例。

    离线兜底实例供未显式传入 app 的脚本/工具调用，HTTP 请求始终使用请求级 AppContext 或显式注入；
    兜底关闭时（测试）未注入直接抛 RuntimeError，绝不静默打开真实数据目录。
    """
    if app is not None:
        return app
    cur = _CURRENT_APP.get()
    if cur is not None:
        return cur
    if not _FALLBACK_ENABLED:
        raise RuntimeError("未注入 AppContext 且离线兜底已关闭（测试中请显式传入 app）")
    with _FALLBACK_INIT_LOCK:
        global _FALLBACK_APP
        if _FALLBACK_APP is None:
            _FALLBACK_APP = AppContext(app_config.Settings.resolve())
        return _FALLBACK_APP
