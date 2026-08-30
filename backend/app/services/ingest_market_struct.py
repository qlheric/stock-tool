"""P1 市场结构数据入库逻辑（幂等 upsert）。"""
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.market_struct import (
    ConceptDaily,
    ConceptEvent,
    LhbInstitution,
    LhbSeat,
    LhbStock,
    NorthFlowDaily,
)

logger = get_logger("ingest_market_struct", "data")


def _exists(db: Session, model, **filters) -> bool:
    return db.query(model.id).filter_by(**filters).first() is not None


def upsert_lhb_stocks(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, LhbStock, symbol=rec["symbol"], trade_date=rec["trade_date"], reason=rec["reason"]):
            continue
        db.add(LhbStock(**rec))
        inserted += 1
    db.commit()
    return inserted


def backfill_lhb_rets(db: Session, records: list[dict]) -> int:
    """回填上榜后N日涨跌幅（东财对早期上榜日逐步回填，已有行需 UPDATE 而非跳过）。"""
    updated = 0
    for rec in records:
        row = (
            db.query(LhbStock)
            .filter_by(symbol=rec["symbol"], trade_date=rec["trade_date"], reason=rec["reason"])
            .first()
        )
        if row is None:
            continue
        changed = False
        for k in ("ret_1d", "ret_2d", "ret_5d", "ret_10d"):
            v = rec.get(k)
            if v is not None and getattr(row, k) is None:
                setattr(row, k, v)
                changed = True
        if changed:
            updated += 1
    db.commit()
    return updated


def upsert_lhb_institutions(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, LhbInstitution, symbol=rec["symbol"], trade_date=rec["trade_date"], reason=rec["reason"]):
            continue
        db.add(LhbInstitution(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_lhb_seats(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, LhbSeat, seat_name=rec["seat_name"], trade_date=rec["trade_date"]):
            continue
        db.add(LhbSeat(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_north_flow(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, NorthFlowDaily, trade_date=rec["trade_date"]):
            continue
        db.add(NorthFlowDaily(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_concept_events(db: Session, records: list[dict]) -> int:
    inserted = 0
    for rec in records:
        if _exists(db, ConceptEvent, event_date=rec["event_date"], concept_name=rec["concept_name"]):
            continue
        db.add(ConceptEvent(**rec))
        inserted += 1
    db.commit()
    return inserted


def upsert_concept_daily(db: Session, records: list[dict]) -> int:
    """概念指数日线批量入库。

    先一次性查出涉及概念已存在的 (code, date) 集合，只插缺失行
    （避免 375 概念 × 数百行逐行 exists 查询）。
    """
    if not records:
        return 0
    codes = sorted({r["concept_code"] for r in records})
    existing = set(
        db.query(ConceptDaily.concept_code, ConceptDaily.trade_date)
        .filter(ConceptDaily.concept_code.in_(codes))
        .all()
    )
    inserted = 0
    for rec in records:
        key = (rec["concept_code"], rec["trade_date"])
        if key in existing or not rec["trade_date"]:
            continue
        db.add(ConceptDaily(**rec))
        existing.add(key)
        inserted += 1
    db.commit()
    return inserted
