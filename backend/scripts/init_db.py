"""初始化数据库。

用法（在 backend/ 目录下）：
    python -m scripts.init_db
"""
from app import models  # noqa: F401  导入以注册全部 ORM 模型
from app.core.database import Base, engine
from app.core.logging import get_logger

logger = get_logger("init_db", "sys")


def main() -> None:
    Base.metadata.create_all(bind=engine)
    logger.info("数据库初始化完成: %s", engine.url)


if __name__ == "__main__":
    main()
