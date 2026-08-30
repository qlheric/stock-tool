"""轻量 TTL 内存缓存层。

用于缓存实时数据接口（overview/fund-overview 等），避免每次请求都拉取外部数据源。

策略：
- 交易时段（9:15-15:05）：实时数据 TTL 较短（如 15s）
- 非交易时段：TTL 较长（如 10min），数据不变
"""
from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Any


class TTLCache:
    def __init__(self):
        self._store: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            item = self._store.get(key)
            if item is None:
                return None
            expire_at, value = item
            if time.monotonic() > expire_at:
                self._store.pop(key, None)
                return None
            return value

    def get_stale(self, key: str) -> Any | None:
        """返回缓存值（即使已过期也不清除、不删除），无缓存则 None。

        用于外部数据源失败时降级返回旧数据（stale-while-revalidate），避免页面报错。
        """
        with self._lock:
            item = self._store.get(key)
            if item is None:
                return None
            return item[1]

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        with self._lock:
            self._store[key] = (time.monotonic() + ttl_seconds, value)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


cache = TTLCache()


def is_trading_time(now: dt.datetime | None = None) -> bool:
    """判断当前是否为 A 股交易时段（9:15-15:05）。"""
    now = now or dt.datetime.now()
    t = now.time()
    return dt.time(9, 15) <= t <= dt.time(15, 5)


def realtime_ttl() -> float:
    """实时数据 TTL：交易时段短（15s），非交易时段长（10min）。"""
    return 15.0 if is_trading_time() else 600.0
