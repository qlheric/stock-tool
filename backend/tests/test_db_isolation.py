"""测试库隔离的常驻守卫（P0，2026-09-11）。

断言：测试进程里 app 的引擎**必须**连在测试库上，绝不能是生产库 `stock_tool.db`。
本文件是 conftest 保险丝的「正面证明」——保险丝防的是启动配置错，
这里防的是「启动对了、跑到一半引擎被换回生产库」。
"""
from pathlib import Path

from app.core import database as db_mod
from app.core.config import settings


def _is_test_url(url: str) -> bool:
    """**必须与 conftest._is_test_url 同口径**：内存库，或库文件名含 test。

    不能只写 `"test" in url` —— `sqlite:///:memory:` 是合法测试库但 URL 里没有 "test"
    （2026-09-11 实跑发现：用内存库跑本文件会假失败，与本 P0 单的保险丝口径自相矛盾）。
    """
    if ":memory:" in url or url == "sqlite://":
        return True
    return "test" in Path(url.split("///")[-1]).name.lower()


def _url_of(engine) -> str:
    return str(engine.url)


def test_engine_points_to_test_db():
    """app 引擎 / SessionLocal 绑定 / settings 三处都必须是测试库。"""
    url = _url_of(db_mod.engine)
    assert _is_test_url(url), f"引擎未指向测试库：{url}"

    session_url = _url_of(db_mod.SessionLocal.kw["bind"])
    assert _is_test_url(session_url), f"SessionLocal 未指向测试库：{session_url}"

    assert _is_test_url(settings.database_url), (
        f"settings.database_url 未指向测试库：{settings.database_url}"
    )


def test_production_db_not_writable_by_tests():
    """反向断言：解析出的库文件名不得是生产库名。"""
    name = Path(_url_of(db_mod.engine).split("///")[-1]).name.lower()
    assert name != "stock_tool.db", f"测试引擎指向了生产库：{name}"


def test_tests_do_not_write_production_logs():
    """反向断言：测试进程里不得挂文件日志 handler（否则污染生产 `logs/`）。

    背景（2026-09-11 0958 单 ①）：`test_scheduler_hardening.py` 直接调
    `scheduler._on_job_error(ev)`，合成的 `ValueError('boom')` 经 app logger 落进
    **生产日志** `logs/sys-YYYYMMDD.log`（实证 sys-20260906.log:3 时间戳 08:33:02、
    同秒 3 条不同 job_id），排查时会误判成「生产调度器真的崩了」。
    修法见 conftest 顶部的 `_build_file_handler` 替换为 NullHandler；本测试锁死它。
    """
    import logging as _std

    from app.core.logging import DayRotatingFileHandler

    leaks = [
        (name, str(getattr(handler, "_path", "?")))
        for name, obj in list(_std.Logger.manager.loggerDict.items())
        if name.startswith("stocktool.")
        for handler in getattr(obj, "handlers", [])
        if isinstance(handler, DayRotatingFileHandler)
    ]
    assert not leaks, f"测试进程挂了文件日志 handler，会污染生产日志：{leaks}"
