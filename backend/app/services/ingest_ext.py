"""资金 / 衍生品 / 国际市场数据入库逻辑（幂等 upsert）。"""
import datetime as dt

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.fundflow import BigDeal, IndustryFlow
from app.models.futures_market import FuturesDaily, MarketDaily
from app.models.north_margin import MarginDetail, NorthHold, NorthSummary

logger = get_logger("ingest_ext", "data")


def _exists(db: Session, model, **filters) -> bool:
    return db.query(model.id).filter_by(**filters).first() is not None


# ---------- 大单成交 ----------

def upsert_big_deals(db: Session, records: list[dict]) -> int:
    """写入大单成交（滚动快照语义：先删除今日已有记录再插入，避免累积重复）。"""
    today = dt.date.today().isoformat()
    db.query(BigDeal).filter(BigDeal.trade_time.like(f"{today}%")).delete(
        synchronize_session=False
    )
    inserted = 0
    for rec in records:
        db.add(BigDeal(**rec))
        inserted += 1
    db.commit()
    return inserted


# ---------- 行业资金流 ----------

def upsert_industry_flows(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, IndustryFlow, industry=rec["industry"], trade_date=rec["trade_date"]):
            continue
        db.add(IndustryFlow(**rec))
        inserted += 1
    db.commit()
    return inserted


# ---------- 北向持股 ----------

def upsert_north_holds(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, NorthHold, ts_code=rec["ts_code"], trade_date=rec["trade_date"]):
            continue
        db.add(NorthHold(**rec))
        inserted += 1
    db.commit()
    return inserted


# ---------- 北向汇总 ----------

def upsert_north_summaries(db: Session, records: list[dict]) -> int:
    """写入北向汇总（滚动快照：先清当日再插入，接口会返回重复 item）。"""
    if records:
        day = records[0]["trade_date"]
        db.query(NorthSummary).filter(NorthSummary.trade_date == day).delete(
            synchronize_session=False
        )
    inserted = 0
    for rec in records:
        db.add(NorthSummary(**rec))
        inserted += 1
    db.commit()
    return inserted


# ---------- 融资融券 ----------

def upsert_margin_details(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, MarginDetail, ts_code=rec["ts_code"], trade_date=rec["trade_date"]):
            continue
        db.add(MarginDetail(**rec))
        inserted += 1
    db.commit()
    return inserted


# ---------- 股指期货 ----------

def upsert_futures_daily(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, FuturesDaily, fut_code=rec["fut_code"], trade_date=rec["trade_date"]):
            continue
        db.add(FuturesDaily(**rec))
        inserted += 1
    db.commit()
    return inserted


# ---------- 国际市场 ----------

def upsert_market_daily(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, MarketDaily, item_code=rec["item_code"], trade_date=rec["trade_date"]):
            continue
        db.add(MarketDaily(**rec))
        inserted += 1
    db.commit()
    return inserted
