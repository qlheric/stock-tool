"""测试公共环境：**强制测试库隔离**（P0 铁律）+ 关闭鉴权 + 清理推送去重缓存。

背景（2026-09-11 P0 单 `20260911-0900-claude-test-db-isolation-p0`）：
`app/core/config.py:30` 的 `database_url` 默认直指生产库 `data/stock_tool.db`，
而 `backend/tests/` 下多个测试用 `SessionLocal()` 直连生产库并 `DELETE`——
跑一次 `pytest` 就会按日期删生产数据（87 行消失事故）甚至整表清空进化权重。

本文件是**唯一收口点**（fail-fast，宁可不跑）：
1. 解析测试库 URL：`TEST_DATABASE_URL` > `DATABASE_URL` > 默认 `data/stock_tool_test.db`；
2. **保险丝**：解析结果若指向生产库 → 直接中止，一个测试都不跑；
3. **隔离**：把 `settings.database_url` + `app.core.database.engine/SessionLocal`
   重绑到测试库，并回扫已导入的 `app.*` 模块，替换它们顶层 import 拿走的旧引用；
4. **前置**：session 启动时跑 `scripts/ensure_schema_columns.py --db <测试库> --apply`，
   保证测试库与 ORM 模型同构（否则测试自己会因缺列报错）。
"""
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

# Windows 控制台默认 GBK，保险丝横幅的中文/符号会乱码 → 强制 UTF-8 输出
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):  # 被重定向/已包装时忽略
        pass

# ---- 测试不得污染生产日志（2026-09-11，0958 单 ① 的日志侧） ----
# 背景：`test_scheduler_hardening.py` 直接调 `scheduler._on_job_error(ev)`，
# 会把合成的 `ValueError('boom')` 经 app logger 写进**生产日志** `logs/sys-YYYYMMDD.log`
# （实证：logs/sys-20260906.log:3 时间戳 08:33:02、同一秒 3 条不同 job_id）——
# DSH 事后排查时误判为「生产调度器真的崩了」，故必须隔离。
# 修法：把文件 handler 工厂换成 NullHandler。app logger 是懒加载（首次 get_logger
# 才建 handler，之后靠 `if logger.handlers` 短路复用），本 patch 在任何 app logger
# 被创建之前执行 ⇒ 全程不会有 handler 打开生产日志文件。
# 测试不依赖文件日志（已 grep 确认无 caplog / logs 断言），故直接丢弃即可。
from app.core import logging as _app_logging  # noqa: E402

_app_logging._build_file_handler = lambda filename, level: logging.NullHandler()

_ROOT = Path(__file__).resolve().parents[2]  # stock-tool/
_DEFAULT_TEST_DB = _ROOT / "data" / "stock_tool_test.db"


def _db_path_of(url: str) -> str:
    """从 SQLAlchemy URL 里取出库文件路径（非 sqlite 则原样返回）。"""
    if ":///" in url:
        return url.split(":///", 1)[1]
    if "://" in url:
        return url.split("://", 1)[1]
    return url


def _is_test_url(url: str) -> bool:
    """测试库判据：内存库，或文件名含 test（大小写不敏感）。"""
    if ":memory:" in url or url == "sqlite://":
        return True
    return "test" in Path(_db_path_of(url)).name.lower()


TEST_DB_URL = (
    os.environ.get("TEST_DATABASE_URL")
    or os.environ.get("DATABASE_URL")
    or f"sqlite:///{_DEFAULT_TEST_DB.as_posix()}"
)

# ⚠️ 横幅**故意全用 ASCII**（中文说明见上方文件 docstring）：
# 实测 Windows 控制台 / pytest 的 TerminalWriter 编码为 GBK，且它在 conftest 加载前就定死，
# 顶部 reconfigure 与 stderr.buffer 直写 UTF-8 **都救不了**（字节正确、终端按 GBK 解 → 乱码）。
# 乱码中文的信息量为零，故这里取「任何编码下都可读」的 ASCII 横幅。
_BANNER = """
================================================================================
[FUSE] Test run REFUSED: the resolved database is NOT a test database!
  resolved : {url}
  prod db  : {prod}
  rule     : db filename must contain "test" (or be ":memory:")
  fix      : do NOT point DATABASE_URL at prod; specify a test db instead:
             TEST_DATABASE_URL=sqlite:///<...>stock_tool_test.db
  why      : backend/tests/ contains tests that DELETE production rows
             (87-row loss incident, 2026-09-11). Refusing to start is safer.
================================================================================
"""


def _fuse_abort() -> None:
    raise pytest.UsageError(
        _BANNER.format(url=TEST_DB_URL, prod=_ROOT / "data" / "stock_tool.db").strip()
    )


def _bind_test_engine(url: str):
    """把 app 的数据库引擎/会话整体改绑到测试库（含已导入模块的旧引用）。"""
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from app.core import database as db_mod
    from app.core.config import settings

    settings.database_url = url

    old_engine, old_session = db_mod.engine, db_mod.SessionLocal
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db_mod.engine, db_mod.SessionLocal = engine, session

    # 测试模块在顶部 `from app.core.database import SessionLocal`——
    # 本 conftest 在收集前加载，故后导入的模块自然拿到新对象；
    # 但 conftest 自身已触发的 app.* 模块（如 push_service）要回扫替换旧引用。
    for name, mod in list(sys.modules.items()):
        if mod is None or not name.startswith("app"):
            continue
        if getattr(mod, "SessionLocal", None) is old_session:
            setattr(mod, "SessionLocal", session)
        if getattr(mod, "engine", None) is old_engine:
            setattr(mod, "engine", engine)
    return engine


# ---- 收集开始前完成：保险丝 + 引擎改绑（必须早于测试模块的顶层 import） ----
if not _is_test_url(TEST_DB_URL):
    _fuse_abort()

bind_test_engine = _bind_test_engine(TEST_DB_URL)


def _ensure_test_schema(url: str) -> None:
    """测试库与模型对齐（幂等，只加列）；内存库无需处理。"""
    if os.environ.get("SKIP_TEST_DB_ENSURE") == "1" or ":memory:" in url:
        return
    script = _ROOT / "scripts" / "ensure_schema_columns.py"
    if not script.exists():
        return
    print(f"[conftest] 前置：ensure_schema_columns.py --db {_db_path_of(url)} --apply")
    subprocess.run(
        [sys.executable, str(script), "--db", _db_path_of(url), "--apply"],
        check=False,
    )


@pytest.fixture(scope="session", autouse=True)
def _ensure_schema():
    """session 级前置：保证测试库 schema 与模型同构。"""
    _ensure_test_schema(TEST_DB_URL)
    yield


@pytest.fixture
def test_db_guard():
    """删除/写入前的最后一道保险：会话必须连在测试库上，否则直接 fail。

    典型用法（清理 fixture）：
        db = SessionLocal()
        try:
            test_db_guard(db)      # 非测试库 → 拒绝删除
            db.query(X).delete()
            db.commit()
        finally:
            db.close()
    """

    def _guard(db) -> None:
        url = str(db.get_bind().url)
        if not _is_test_url(url):
            pytest.fail(
                f"[隔离保险] 清理会话连在非测试库上，拒绝执行删除/写入：{url}\n"
                f"（生产库只读；请检查是否绕过了 conftest 的引擎改绑）"
            )

    return _guard


# ---- 推送去重落点隔离（2026-10-02 P1 单 §二.2）----
# 背景：push_message 的去重状态**落盘**（push_service.py 原硬编码到生产 data/push_dedup.json）。
# 测试跑一次就往生产文件写测试键（实证键 `2026-10-02:标题`），之后同日同标题的**真实**告警
# 被「去重跳过」而漏推（吃钱族）。conftest 原只清内存 `_push_cache`、落盘文件未重定向 ⇒ 补此 fixture。
@pytest.fixture(scope="session", autouse=True)
def _isolate_push_dedup(tmp_path_factory):
    """会话级：把推送去重落点重定向到临时目录，并断言它**不在生产 `stock-tool/data/` 之下**。

    断言**能红**：若 `PUSH_DEDUP_FILE` 未设（或指向 data/），`_push_cache_file()` 会落回生产路径
    ⇒ 下方断言失败（红/绿两次输出见交付件）。
    """
    from app.services import push_service

    tmp_dir = tmp_path_factory.mktemp("push_dedup")
    os.environ["PUSH_DEDUP_FILE"] = str(tmp_dir / "push_dedup.json")
    # 2026-12-16 交叉验证修：告警降级状态同样绝不能落到生产 data/alert_streak.json
    os.environ["ALERT_STREAK_FILE"] = str(tmp_dir / "alert_streak.json")
    resolved = push_service._push_cache_file().resolve()
    prod_data = (_ROOT / "data").resolve()
    assert prod_data not in resolved.parents, (
        f"[隔离保险] 推送去重落点仍在生产 data/ 之下：{resolved}"
    )
    yield


@pytest.fixture(autouse=True)
def _test_env():
    # 测试直接调 API：.env 已配置 access_token，不改则全部 401
    from app.core.config import settings
    from app.services import push_service

    settings.access_token = ""
    settings.e3_true_oos_split = False  # 2026-12-16：隔离；环境文件若置 true，delenv 的默认关用例才不会误红
    # 推送去重：内存 dict 跨测试共享会误判去重；落盘文件（已由 _isolate_push_dedup 重定向到 tmp）
    # 同样要每测试清空，否则后一个用例会读到前一个用例写的键 ⇒ 假「去重跳过」。
    push_service._push_cache.clear()
    try:
        push_service._push_cache_file().unlink(missing_ok=True)
    except OSError:
        pass
    yield
    push_service._push_cache.clear()
