"""P2 限售解禁入库逻辑（幂等：symbol+free_date+free_type 去重）。"""
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.unlock import UnlockEvent

logger = get_logger("ingest_unlock", "data")


def _exists(db: Session, symbol: str, free_date: str, free_type: str) -> bool:
    """判断同股同日同类型的解禁记录是否已存在。"""
    return (
        db.query(UnlockEvent.id)
        .filter_by(symbol=symbol, free_date=free_date, free_type=free_type)
        .first()
        is not None
    )


def upsert_unlocks(db: Session, records: list[dict]) -> int:
    """逐条插入缺失的解禁记录，返回新增行数。"""
    inserted = 0
    for rec in records:
        if _exists(db, rec["symbol"], rec["free_date"], rec["free_type"]):
            continue
        db.add(UnlockEvent(**rec))
        inserted += 1
    db.commit()
    return inserted
