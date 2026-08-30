"""增强数据入库逻辑（新闻/财务/估值，幂等 upsert）。"""
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.enhance import FinancialMetric, StockNews, ValuationDaily

logger = get_logger("ingest_enhance", "data")


def _exists(db: Session, model, **filters) -> bool:
    return db.query(model.id).filter_by(**filters).first() is not None


def upsert_news(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, StockNews, ts_code=rec["ts_code"], title=rec["title"], publish_time=rec["publish_time"]):
            continue
        db.add(StockNews(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_financial(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, FinancialMetric, ts_code=rec["ts_code"], report_date=rec["report_date"]):
            continue
        db.add(FinancialMetric(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_valuation(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, ValuationDaily, ts_code=rec["ts_code"], indicator=rec["indicator"], trade_date=rec["trade_date"]):
            continue
        db.add(ValuationDaily(**rec))
        inserted += 1
    db.commit()
    return inserted
