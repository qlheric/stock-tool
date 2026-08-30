"""B3 涨停四池 + 涨停揭秘 + 同花顺热点 入库逻辑（幂等 upsert）。

采集记录可能缺字段（不同接口字段不同），构造 ORM 时只传模型实际存在的列。
"""
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.zt_pool import (
    DtPool,
    ThsHot,
    ThsLimitUp,
    YztPool,
    ZbPool,
    ZtPool,
)

logger = get_logger("ingest_zt", "data")


def _exists(db: Session, model, **filters) -> bool:
    return db.query(model.id).filter_by(**filters).first() is not None


def _upsert(db: Session, model, records: list[dict]) -> int:
    """通用幂等 upsert：按 (trade_date, symbol) 跳过已存在，只传模型存在的列。"""
    if not records:
        return 0
    cols = {c.name for c in model.__table__.columns if c.name != "id"}
    inserted = 0
    for rec in records:
        if _exists(db, model, trade_date=rec["trade_date"], symbol=rec["symbol"]):
            continue
        db.add(model(**{k: rec[k] for k in cols if k in rec}))
        inserted += 1
    db.commit()
    return inserted


def upsert_zt_pool(db: Session, records: list[dict]) -> int:
    """涨停池入库（幂等）。"""
    return _upsert(db, ZtPool, records)


def upsert_zb_pool(db: Session, records: list[dict]) -> int:
    """炸板池入库（幂等）。"""
    return _upsert(db, ZbPool, records)


def upsert_dt_pool(db: Session, records: list[dict]) -> int:
    """跌停池入库（幂等）。"""
    return _upsert(db, DtPool, records)


def upsert_yzt_pool(db: Session, records: list[dict]) -> int:
    """昨日涨停池入库（幂等）。"""
    return _upsert(db, YztPool, records)


def upsert_ths_limit_up(db: Session, records: list[dict]) -> int:
    """同花顺涨停揭秘入库（幂等）。"""
    return _upsert(db, ThsLimitUp, records)


def upsert_ths_hot(db: Session, records: list[dict]) -> int:
    """同花顺热点入库（幂等）。"""
    return _upsert(db, ThsHot, records)
