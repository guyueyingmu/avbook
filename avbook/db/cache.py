"""有界缓存 BoundedCache（LRU + TTL + 过期清理 + singleflight）。

每个 CatalogRepo 实例持有一个独立的 BoundedCache；缓存键由调用方显式拼入主库指纹与
用户数据版本（`stamp` / `user_data_version`），数据变更即切换新键，无需手动清缓存。
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Callable


class BoundedCache:
    """线程安全的 LRU + TTL 有界缓存，支持同 key singleflight 加载与过期惰性清理。"""

    def __init__(self, maxsize: int = 512, default_ttl: float = 120.0, clock=time.monotonic) -> None:
        if int(maxsize) <= 0:
            raise ValueError("maxsize 必须为正整数")
        self.maxsize = int(maxsize)
        self.default_ttl = float(default_ttl)
        self._clock = clock
        self._lock = threading.Lock()
        self._data: "OrderedDict[object, tuple[float, object]]" = OrderedDict()
        self._inflight: dict[object, threading.Event] = {}

    def _purge_expired_locked(self, now: float) -> None:
        expired = [k for k, (exp, _v) in self._data.items() if now >= exp]
        for k in expired:
            del self._data[k]

    def get(self, key, default=None):
        now = self._clock()
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return default
            exp, val = hit
            if now >= exp:
                del self._data[key]
                return default
            self._data.move_to_end(key)
            return val

    def put(self, key, value, ttl: "float | None" = None) -> None:
        ttl_s = self.default_ttl if ttl is None else float(ttl)
        with self._lock:
            self._purge_expired_locked(self._clock())
            self._data[key] = (self._clock() + max(0.001, ttl_s), value)
            self._data.move_to_end(key)
            while len(self._data) > self.maxsize:
                self._data.popitem(last=False)

    def get_or_load(self, key, loader: Callable, ttl: "float | None" = None):
        """缓存未命中时加载；同一时刻同一 key 仅允许一个线程执行 loader，其余线程等待共享结果。"""
        ttl_s = self.default_ttl if ttl is None else float(ttl)
        while True:
            now = self._clock()
            with self._lock:
                hit = self._data.get(key)
                if hit is not None:
                    exp, val = hit
                    if now < exp:
                        self._data.move_to_end(key)
                        return val
                    del self._data[key]
                ev = self._inflight.get(key)
                if ev is None:
                    ev = threading.Event()
                    self._inflight[key] = ev
                    leader = True
                else:
                    leader = False
            if leader:
                try:
                    val = loader()
                except BaseException:
                    with self._lock:
                        self._inflight.pop(key, None)
                        ev.set()
                    raise
                with self._lock:
                    self._purge_expired_locked(self._clock())
                    self._data[key] = (self._clock() + max(0.001, ttl_s), val)
                    self._data.move_to_end(key)
                    while len(self._data) > self.maxsize:
                        self._data.popitem(last=False)
                    self._inflight.pop(key, None)
                    ev.set()
                return val
            # follower：等待 leader 完成；leader 异常退出时循环重新竞争成为新 leader
            ev.wait(timeout=60.0)
            with self._lock:
                hit = self._data.get(key)
            if hit is not None:
                with self._lock:
                    hit2 = self._data.get(key)
                    if hit2 is not None and self._clock() < hit2[0]:
                        self._data.move_to_end(key)
                        return hit2[1]

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            self._purge_expired_locked(self._clock())
            return len(self._data)
