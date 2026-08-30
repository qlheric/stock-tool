"""指标计算服务：从K线计算指标并落库 / 查询。

- compute_and_store(ts_code)：重算某股票全部指标并 upsert 到 indicator_daily
- get_indicator_series(ts_code, limit)：读取指标序列（无缓存时自动计算）
"""
import pandas as pd
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.indicators import INDICATOR_COLUMNS, compute_all
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily

logger = get_logger("indicator_service", "calc")


def kline_to_df(rows: list[KlineDaily]) -> pd.DataFrame:
    """ORM 行 -> 指标计算所需 DataFrame（升序）。"""
    rows = sorted(rows, key=lambda r: r.trade_date)
    return pd.DataFrame(
        [
            {
                "date": r.trade_date,
                "open": r.open,
                "high": r.high,
                "low": r.low,
                "close": r.close,
                "vol": r.vol,
                "amount": r.amount,
            }
            for r in rows
        ]
    )


def compute_and_store(ts_code: str, lookback: int = 400) -> int:
    """重算某股票指标并写入 indicator_daily（先清后插）。返回写入行数。"""
    db = SessionLocal()
    try:
        rows = (
            db.execute(
                select(KlineDaily)
                .where(KlineDaily.ts_code == ts_code)
                .order_by(KlineDaily.trade_date.desc())
                .limit(lookback)
            )
            .scalars()
            .all()
        )
        if not rows:
            return 0
        df = kline_to_df(rows)
        out = compute_all(df)

        db.query(IndicatorDaily).filter(IndicatorDaily.ts_code == ts_code).delete(
            synchronize_session=False
        )
        inserted = 0
        for _, row in out.iterrows():
            if pd.isna(row["close"]):
                continue
            rec = {col: (None if pd.isna(row[col]) else float(row[col])) for col in INDICATOR_COLUMNS}
            db.add(
                IndicatorDaily(
                    ts_code=ts_code,
                    trade_date=str(row["date"])[:10],
                    **rec,
                )
            )
            inserted += 1
        db.commit()
        logger.info("指标落库 %s: %d 行", ts_code, inserted)
        return inserted
    finally:
        db.close()


def get_indicator_series(ts_code: str, limit: int = 250) -> list[dict]:
    """查询指标序列（新→旧）。无缓存时自动计算。"""
    db = SessionLocal()
    try:
        rows = (
            db.execute(
                select(IndicatorDaily)
                .where(IndicatorDaily.ts_code == ts_code)
                .order_by(IndicatorDaily.trade_date.desc())
                .limit(limit)
            )
            .scalars()
            .all()
        )
        if not rows:  # 缓存为空 -> 自动计算
            compute_and_store(ts_code)
            rows = (
                db.execute(
                    select(IndicatorDaily)
                    .where(IndicatorDaily.ts_code == ts_code)
                    .order_by(IndicatorDaily.trade_date.desc())
                    .limit(limit)
                )
                .scalars()
                .all()
            )
        result = []
        for r in rows:
            result.append(
                {
                    "trade_date": r.trade_date,
                    **{col: getattr(r, col) for col in INDICATOR_COLUMNS},
                }
            )
        return result
    finally:
        db.close()
