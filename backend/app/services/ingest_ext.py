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

# 源返空时的推送标题（push_message 按「同日同标题」去重，天然幂等）
_BIG_DEAL_EMPTY_TITLE = "大单成交源返空"


def upsert_big_deals(db: Session, records: list[dict]) -> dict:
    """写入大单成交（滚动快照语义：先删除今日已有记录再插入，避免累积重复）。

    2026-10-03 A2：**源返空不得清空当日**。原实现无条件先删再插 ⇒ 上游空返时当日整表
    被清空、函数照常返回 0，日志与「今天确无大单」不可分（fund_adapter.py:38-39 空返无
    日志）。现改为：空返直接跳过（不删不插）；若空返当日**已有数据**（即旧逻辑会「删 N
    行、插 0 行」的那一次）⇒ ERROR + 推送。

    :return: {"deleted": 本次被清理的旧行数, "inserted": 本次写入行数}
    """
    today = dt.date.today().isoformat()
    day_filter = BigDeal.trade_time.like(f"{today}%")
    if not records:
        kept = db.query(BigDeal.id).filter(day_filter).count()
        if kept:
            logger.error(
                "大单成交源返空：当日已有 %d 行，本次不清理（旧逻辑会清空当日）", kept
            )
            from app.services.push_service import push_message  # 延迟导入避免循环依赖

            push_message(
                _BIG_DEAL_EMPTY_TITLE,
                f"{today} 大单成交源返空，当日已有 {kept} 行**未被清理**。"
                "请检查东财 stock_fund_flow_big_deal 上游是否异常。",
            )
        else:
            logger.info("大单成交源返空：当日无既有数据，跳过（不删不插）")
        return {"deleted": 0, "inserted": 0}
    deleted = db.query(BigDeal).filter(day_filter).delete(synchronize_session=False)
    for rec in records:
        db.add(BigDeal(**rec))
    db.commit()
    # 该表无唯一约束（见 models/fundflow.py:13-17），无跳过分支 ⇒ 写入数 == 入参数
    return {"deleted": deleted, "inserted": len(records)}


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
