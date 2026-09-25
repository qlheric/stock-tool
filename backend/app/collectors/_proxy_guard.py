"""系统/环境代理守卫：死代理不得让外部数据源静默归零。

事故（2026-09-24 早盘宝 · 派单 `20260924-0950`）：
    Windows 系统代理被指到 `127.0.0.1:7897`（该端口**无监听进程**），
    akshare 内部走 `requests.get` ⇒ 默认 `trust_env` 读到该死代理 ⇒ 全市场快照 ProxyError，
    腾讯主源 + 新浪兜底**双双全灭** ⇒ `fetch_spot` 返回 0 条
    ⇒ 早盘宝「一只都没扫到」却报「今日无入选股票」，主力产品之一全天静默消失。

策略（对齐派单 §二.2）：
    ① **优先直连** —— 有代理配置但端口**不可达**时，强制本次请求绕开代理；
    ② **代理确实可达**（TCP 探测通过）时才允许走代理（如本机真的开着 clash）；
    ③ 代理不可达且直连也失败 ⇒ **异常如实向上冒**，绝不静默变成 0 条。

本模块只陈述「代理可用性事实」，不改任何业务口径/阈值/时点。
"""
import socket
import time
from urllib.request import getproxies

_logger = None


def _log():
    """惰性取 logger —— **不得**在模块级创建。

    本模块经 `app/__init__.py:2` → `_timeout_patch` 被**无条件**导入，若在模块级
    `get_logger(...)`，则每个测试进程都会挂上生产文件 handler ⇒
    `tests/test_db_isolation.py::test_tests_do_not_write_production_logs` 直接红（首版即栽于此）。
    改为只在真要写日志时才创建：正常环境无死代理 ⇒ 永不创建。
    """
    global _logger
    if _logger is None:
        from app.core.logging import get_logger

        _logger = get_logger("proxy_guard", "data")
    return _logger


_PROBE_TTL = 60.0  # 探测结果缓存秒数（避免每个请求都做一次 TCP 探测）
_PROBE_TIMEOUT = 0.8  # TCP 探测超时（秒）

# 传给 requests 的「显式直连」标记：值为 None 时 requests 的信任环境逻辑不会覆盖它，
# 该协议的代理解析结果即 None ⇒ 直连（requests 官方支持的写法，等价于 trust_env=False）。
DIRECT_PROXIES = {"http": None, "https": None}

_cache = None  # (单调时钟刻, 是否可达)


def _proxy_endpoints() -> list[tuple[str, int]]:
    """把系统/环境代理配置解析成 (host, port) 列表（去重，保序）。"""
    seen: dict[tuple[str, int], None] = {}
    for key in ("http", "https"):
        url = getproxies().get(key)
        if not url:
            continue
        hostport = url.split("://")[-1].split("/")[0]
        host, sep, port = hostport.rpartition(":")
        if not sep:
            continue
        try:
            seen[(host, int(port))] = None
        except ValueError:
            continue
    return list(seen)


def _tcp_alive(host: str, port: int) -> bool:
    """TCP 探测：端口是否真的有监听。"""
    sock = socket.socket()
    sock.settimeout(_PROBE_TIMEOUT)
    try:
        sock.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def system_proxy_alive() -> bool:
    """系统/环境代理端口是否真的可达（带 60s 缓存）。无代理配置 ⇒ False。"""
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[0] < _PROBE_TTL:
        return _cache[1]
    endpoints = _proxy_endpoints()
    alive = any(_tcp_alive(host, port) for host, port in endpoints)
    if endpoints and not alive:
        _log().warning("系统/环境代理 %s 端口不可达 ⇒ 判定为死代理，本轮请求一律直连", endpoints)
    _cache = (now, alive)
    return alive


def should_force_direct() -> bool:
    """是否应当强制直连：**存在代理配置但端口不可达**。

    无代理配置时返回 False（本来就走直连，无需干预）。
    """
    return bool(_proxy_endpoints()) and not system_proxy_alive()


def invalidate_cache() -> None:
    """清探测缓存（代理状态可能刚刚变化时用）。"""
    global _cache
    _cache = None


def describe() -> str:
    """一行可写进日志/告警的代理状态摘要。"""
    endpoints = _proxy_endpoints()
    if not endpoints:
        return "无代理配置（直连）"
    return f"{endpoints} 可达={system_proxy_alive()} 强制直连={should_force_direct()}"
