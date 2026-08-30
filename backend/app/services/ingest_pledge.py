"""P2 排雷：股权质押数据入库逻辑（幂等 upsert，_exists 跳过已有）。"""
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.pledge import PledgeDetail, PledgeProfile, PledgeRatio

logger = get_logger("ingest_pledge", "data")


def _exists(db: Session, model, **filters) -> bool:
    return db.query(model.id).filter_by(**filters).first() is not None


def upsert_pledge_ratios(db: Session, records: list[dict]) -> int:
    """按 (symbol, trade_date) 幂等插入个股质押比例。"""
    inserted = 0
    for rec in records:
        if _exists(db, PledgeRatio, symbol=rec["symbol"], trade_date=rec["trade_date"]):
            continue
        db.add(PledgeRatio(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_pledge_details(db: Session, records: list[dict]) -> int:
    """按 (symbol, holder, start_date, institution) 幂等插入股东级质押明细。

    同一股东同日可向多家机构质押（akshare 明细存在重复键行），institution 参与去重。
    """
    inserted = 0
    for rec in records:
        if _exists(
            db, PledgeDetail,
            symbol=rec["symbol"], holder=rec["holder"],
            start_date=rec["start_date"], institution=rec.get("institution"),
        ):
            continue
        db.add(PledgeDetail(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_pledge_profile(db: Session, records: list[dict]) -> int:
    """按 trade_date 幂等插入市场整体质押概况。"""
    inserted = 0
    for rec in records:
        if _exists(db, PledgeProfile, trade_date=rec["trade_date"]):
            continue
        db.add(PledgeProfile(**rec))
        inserted += 1
    db.commit()
    return inserted
