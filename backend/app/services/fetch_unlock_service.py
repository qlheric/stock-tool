"""P2 限售解禁采集更新（定时任务入口，也可手动/脚本回补）。"""
import datetime as dt

from app.collectors.unlock_adapter import UnlockAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.ingest_unlock import upsert_unlocks

logger = get_logger("fetch_unlock", "data")


def update_unlocks(days: int = 60) -> int:
    """拉取未来 days 天全市场解禁日历并入库，返回新增行数；异常记日志返回 0。"""
    adapter = UnlockAdapter()
    today = dt.date.today()
    end = today + dt.timedelta(days=days)
    try:
        records = adapter.get_unlock_calendar(
            today.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
        )
        db = SessionLocal()
        try:
            n = upsert_unlocks(db, records)
            logger.info("解禁日历入库: %d 行", n)
            return n
        finally:
            db.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning("解禁日历更新失败: %s", exc)
        return 0
