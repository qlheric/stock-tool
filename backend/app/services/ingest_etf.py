"""ETF / 指数基金入库逻辑（滚动快照 + 幂等 upsert）。"""
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.etf import EtfSpot, FundIndex

logger = get_logger("ingest_etf", "data")


def upsert_etf_spot(db: Session, records: list[dict]) -> int:
    """写入场内 ETF 快照（先清当日再插入，滚动语义）。"""
    if records:
        day = records[0]["snapshot_date"]
        db.query(EtfSpot).filter(EtfSpot.snapshot_date == day).delete(synchronize_session=False)
    db.add_all(EtfSpot(**r) for r in records)
    db.commit()
    return len(records)


def upsert_fund_index(db: Session, records: list[dict]) -> int:
    """写入场外指数基金（按代码 upsert，去重后保留最新）。"""
    # 数据源偶尔返回重复 symbol（如 024071 出现 2 次），按 symbol 去重取最后一条
    deduped: dict[str, dict] = {}
    for rec in records:
        deduped[rec["symbol"]] = rec

    inserted = updated = 0
    for rec in deduped.values():
        existing = db.query(FundIndex).filter(FundIndex.symbol == rec["symbol"]).first()
        if existing is None:
            db.add(FundIndex(**rec))
            inserted += 1
        else:
            for k, v in rec.items():
                setattr(existing, k, v)
            updated += 1
    db.commit()
    return inserted + updated
