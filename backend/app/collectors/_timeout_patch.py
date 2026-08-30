"""全局网络超时补丁：给 requests 模块级 get/post 与 Session.request 补默认超时。

背景：akshare/各数据源内部请求默认无 timeout，个别股票/网络异常会使请求无限挂起
（曾导致全市场 K 线补拉线程卡死、锁残留）。此补丁在 app 包导入时执行，
覆盖服务进程与所有独立脚本（scripts/*.py 均 import app.* → 触发本模块）。
"""
import requests as _requests

_DEFAULT_TIMEOUT = 15  # 秒

_ORIG_GET = _requests.get
_ORIG_POST = _requests.post
_ORIG_SESSION_REQUEST = _requests.Session.request


def _get_with_timeout(url, *args, **kwargs):
    kwargs.setdefault("timeout", _DEFAULT_TIMEOUT)
    return _ORIG_GET(url, *args, **kwargs)


def _post_with_timeout(url, *args, **kwargs):
    kwargs.setdefault("timeout", _DEFAULT_TIMEOUT)
    return _ORIG_POST(url, *args, **kwargs)


def _session_request_with_timeout(self, method, url, *args, **kwargs):
    kwargs.setdefault("timeout", _DEFAULT_TIMEOUT)
    return _ORIG_SESSION_REQUEST(self, method, url, *args, **kwargs)


_requests.get = _get_with_timeout
_requests.post = _post_with_timeout
_requests.Session.request = _session_request_with_timeout
