"""全局网络补丁：① 给 requests/urllib 补默认超时 ② 死代理不得静默（直连优先）。

① 超时（原有）：akshare/各数据源内部请求默认无 timeout，个别股票/网络异常会使请求无限挂起
（曾导致全市场 K 线补拉线程卡死、锁残留）。此补丁在 app 包导入时执行，
覆盖服务进程与所有独立脚本（scripts/*.py 均 import app.* → 触发本模块）。

② 死代理（2026-09-24 新增，派单 `20260924-0950`）：系统代理被指到无监听端口时，
requests（trust_env 默认 True）与 urllib（走 getproxies()）会把**所有**外部源请求
灌进死代理 ⇒ 数据源静默归零。此处统一接入「直连优先、代理确实可达才回退」策略，
一处覆盖 akshare 等库内部的请求（含 `urllib.request.urlopen` 与 `requests.Session`）。
策略与判据见 `app/collectors/_proxy_guard.py` 模块注释。
"""
import urllib.request

import requests as _requests

from app.collectors import _proxy_guard

_DEFAULT_TIMEOUT = 15  # 秒

_ORIG_GET = _requests.get
_ORIG_POST = _requests.post
_ORIG_SESSION_REQUEST = _requests.Session.request
_ORIG_URLOPEN = urllib.request.urlopen

_direct_opener = None  # 惰性构建的「禁代理」urllib opener


def _call_with_proxy_policy(fn, *args, **kwargs):
    """直连优先：命中死代理时绕开；直连失败且代理**确实可达**时才回退代理重试一次。

    ⚠ 代理不可达时**直接 raise**，绝不静默返回空 —— 静默空结果会把「源故障」
    伪装成「今日无行情」（2026-09-24 早盘宝事故的根因之一）。
    """
    if not _proxy_guard.should_force_direct():
        return fn(*args, **kwargs)
    kwargs.setdefault("proxies", _proxy_guard.DIRECT_PROXIES)
    try:
        return fn(*args, **kwargs)
    except Exception:
        if not _proxy_guard.system_proxy_alive():
            raise
        kwargs.pop("proxies", None)
        _proxy_guard.invalidate_cache()
        return fn(*args, **kwargs)


def _get_with_timeout(url, *args, **kwargs):
    kwargs.setdefault("timeout", _DEFAULT_TIMEOUT)
    return _call_with_proxy_policy(_ORIG_GET, url, *args, **kwargs)


def _post_with_timeout(url, *args, **kwargs):
    kwargs.setdefault("timeout", _DEFAULT_TIMEOUT)
    return _call_with_proxy_policy(_ORIG_POST, url, *args, **kwargs)


def _session_request_with_timeout(self, method, url, *args, **kwargs):
    kwargs.setdefault("timeout", _DEFAULT_TIMEOUT)
    return _call_with_proxy_policy(_ORIG_SESSION_REQUEST, self, method, url, *args, **kwargs)


def _urlopen_with_proxy_policy(url, *args, **kwargs):
    """urllib.request.urlopen 默认走 getproxies()，同样会被死代理污染 ⇒ 直连优先。"""
    global _direct_opener
    if not _proxy_guard.should_force_direct():
        return _ORIG_URLOPEN(url, *args, **kwargs)
    if _direct_opener is None:
        _direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        return _direct_opener.open(url, *args, **kwargs)
    except Exception:
        if not _proxy_guard.system_proxy_alive():
            raise
        return _ORIG_URLOPEN(url, *args, **kwargs)


_requests.get = _get_with_timeout
_requests.post = _post_with_timeout
_requests.Session.request = _session_request_with_timeout
urllib.request.urlopen = _urlopen_with_proxy_policy
