"""数据库引擎与会话管理。

起步用 SQLite（WAL 模式 + 外键开启），后期迁移 PostgreSQL 只需改 DATABASE_URL。
"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import DATA_DIR, settings

DATA_DIR.mkdir(parents=True, exist_ok=True)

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
