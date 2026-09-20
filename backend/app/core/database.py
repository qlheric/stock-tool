"""数据库引擎与会话管理。

起步用 SQLite（WAL 模式 + 外键开启），后期迁移 PostgreSQL 只需改 DATABASE_URL。

WAL 治理（2026-09-11 根治）：SQLite 的 `wal_autocheckpoint` 只把 WAL **复位复用**，
**从不收缩文件**（`journal_size_limit` 默认 -1 = 不限制）→ 主库 2434MB 时 WAL 实测涨到 **928MB**。
`journal_size_limit` 是**每连接**设置，必须在这里随连接一起下发（改 DSN 或临时脚本都盖不到全部连接）。
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import DATA_DIR, settings

DATA_DIR.mkdir(parents=True, exist_ok=True)

# WAL 文件上限：每次 checkpoint 后把 -wal 截断到不超过该值（磁盘上限 ≈ 主库 + 64MB）
WAL_SIZE_LIMIT = 64 * 1024 * 1024

# SQLite 需要 check_same_thread=False（FastAPI 多线程访问）
_connect_args = (
    {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
)

engine = create_engine(settings.database_url, connect_args=_connect_args)


if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        # 性能基线（sqlite-optimization skill 推荐）：NORMAL 在 WAL 下足够安全且快
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")  # 锁竞争等待 5s 而非立即报错
        cursor.execute("PRAGMA cache_size=-64000")  # 64MB 页缓存
        cursor.execute("PRAGMA temp_store=MEMORY")  # 排序/临时表走内存
        # WAL 文件上限（根治 WAL 膨胀，见模块 docstring）：stub 编译期常量，无注入风险
        cursor.execute("PRAGMA journal_size_limit=%d" % WAL_SIZE_LIMIT)
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


def get_db():
    """FastAPI 依赖：请求级数据库会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
