"""基础数据入库逻辑（股票列表 / 日K线）。

提供幂等的 upsert 语义：已存在则更新，不存在则插入。
"""
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.kline import KlineDaily, KlineMinute
from app.models.stock import StockBasic

logger = get_logger("ingest", "data")


def upsert_stock_basic(db: Session, records: list[dict]) -> tuple[int, int]:
    """写入股票基础信息。返回 (新增数, 更新数)。"""
    created = updated = 0
    for rec in records:
        symbol = rec["symbol"]
        ts_code = rec.get("ts_code") or _infer_ts_code(symbol)
        existing = (
            db.query(StockBasic).filter(StockBasic.ts_code == ts_code).first()
        )
        if existing is None:
            db.add(
                StockBasic(
                    ts_code=ts_code,
                    symbol=symbol,
                    name=rec["name"],
                    industry=rec.get("industry", ""),
                    market=rec.get("market", ""),
                    list_date=rec.get("list_date", ""),
                    total_share=rec.get("total_share", 0),
                    float_share=rec.get("float_share", 0),
                )
            )
            created += 1
        else:
            existing.name = rec["name"]
            if rec.get("industry"):
                existing.industry = rec["industry"]
            if rec.get("market"):
                existing.market = rec["market"]
            # 补齐 UPDATE 分支原漏写的三列（缺陷：对已存在的行永远刷不新）。
            # 沿用本文件 `if rec.get(x)` 风格 ⇒ 空值/0 不覆盖已有值，不会用缺口盖掉数据。
            if rec.get("list_date"):
                existing.list_date = rec["list_date"]
            if rec.get("total_share"):
                existing.total_share = rec["total_share"]
            if rec.get("float_share"):
                existing.float_share = rec["float_share"]
            updated += 1
    db.commit()
    logger.info("股票基础信息入库完成: 新增 %d, 更新 %d", created, updated)
    return created, updated


def upsert_kline_daily(db: Session, ts_code: str, records: list[dict]) -> int:
    """写入单只股票的日K线（存在则跳过，保持数据不可变）。返回新增条数。"""
    inserted = 0
    for rec in records:
        trade_date = rec["trade_date"]
        exists = (
            db.query(KlineDaily.id)
            .filter(
                KlineDaily.ts_code == ts_code,
                KlineDaily.trade_date == trade_date,
            )
            .first()
        )
        if exists:
            continue
        db.add(
            KlineDaily(
                ts_code=ts_code,
                trade_date=trade_date,
                open=rec.get("open"),
                high=rec.get("high"),
                low=rec.get("low"),
                close=rec.get("close"),
                pre_close=_calc_pre_close(rec),
                pct_chg=rec.get("pct_chg"),
                vol=rec.get("vol"),
                amount=rec.get("amount"),
                adj_factor=rec.get("adj_factor", 1.0),
            )
        )
        inserted += 1
    db.commit()
    return inserted


def upsert_kline_minute(db: Session, ts_code: str, freq: str, records: list[dict]) -> int:
    """写入单只股票的分钟线（存在则跳过）。返回新增条数。"""
    inserted = 0
    for rec in records:
        trade_time = rec["trade_time"]
        exists = (
            db.query(KlineMinute.id)
            .filter(
                KlineMinute.ts_code == ts_code,
                KlineMinute.trade_time == trade_time,
                KlineMinute.freq == freq,
            )
            .first()
        )
        if exists:
            continue
        db.add(
            KlineMinute(
                ts_code=ts_code,
                freq=freq,
                trade_time=trade_time,
                open=rec.get("open"),
                high=rec.get("high"),
                low=rec.get("low"),
                close=rec.get("close"),
                vol=rec.get("vol"),
                amount=rec.get("amount"),
            )
        )
        inserted += 1
    db.commit()
    return inserted


def _calc_pre_close(rec: dict) -> float | None:
    """优先用涨跌额反推昨收：close - change；否则 None。"""
    close = rec.get("close")
    change = rec.get("change")
    if close is not None and change is not None:
        return round(float(close) - float(change), 4)
    return None


def _infer_ts_code(symbol: str) -> str:
    from app.utils.stock_code import symbol_to_ts_code

    return symbol_to_ts_code(symbol)
