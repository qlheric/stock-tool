"""B3 涨停四池 + 涨停揭秘 + 同花顺热点 采集更新（定时任务入口，也可手动回补）。"""
from app.collectors.zt_adapter import ZtAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.services.ingest_zt import (
    upsert_dt_pool,
    upsert_ths_hot,
    upsert_ths_limit_up,
    upsert_yzt_pool,
    upsert_zb_pool,
    upsert_zt_pool,
)

logger = get_logger("fetch_zt", "data")


def _latest_trade_date(db) -> str | None:
    """从 K 线取最近交易日（YYYY-MM-DD），无数据返回 None。"""
    return (
        db.query(KlineDaily.trade_date)
        .order_by(KlineDaily.trade_date.desc())
        .limit(1)
        .scalar()
    )


def _split_date(date: str) -> tuple[str, str]:
    """把 date 规整为 (YYYYMMDD 接口用, YYYY-MM-DD 入库用)。"""
    if len(date) == 8 and date.isdigit():
        return date, f"{date[0:4]}-{date[4:6]}-{date[6:8]}"
    return date.replace("-", ""), date


def update_zt_pools(date: str | None = None) -> dict:
    """涨停四池 + 同花顺揭秘 + 同花顺热点 一键采集落库。

    date 缺省取最近交易日（YYYYMMDD 或 YYYY-MM-DD 均可）。
    每个数据源独立 try/except 容错，失败记 "error"，不让整体崩。
    返回各表入库行数 dict。
    """
    adapter = ZtAdapter()  # 东财四池串行（adapter 内部已 throttle）
    db = SessionLocal()
    try:
        if date is None:
            latest = _latest_trade_date(db)
            if not latest:
                return {"error": "无 K 线数据，无法确定最近交易日"}
            date = latest
        date_compact, date_iso = _split_date(date)

        result: dict = {}
        # 东财四池：串行采集、逐个落库
        for key, fetch, upsert in (
            ("zt_pool", adapter.get_zt_pool, upsert_zt_pool),
            ("zb_pool", adapter.get_zb_pool, upsert_zb_pool),
            ("dt_pool", adapter.get_dt_pool, upsert_dt_pool),
            ("yzt_pool", adapter.get_yzt_pool, upsert_yzt_pool),
        ):
            try:
                rows = fetch(date_compact)
                for r in rows:
                    r["trade_date"] = date_iso
                result[key] = upsert(db, rows)
            except Exception as exc:  # noqa: BLE001
                logger.exception("%s 采集失败: %s", key, exc)
                result[key] = {"error": str(exc)}

        # 同花顺涨停揭秘（date=YYYYMMDD）
        try:
            rows = adapter.get_ths_limit_up(date_compact)
            for r in rows:
                r["trade_date"] = date_iso
            result["ths_limit_up"] = upsert_ths_limit_up(db, rows)
        except Exception as exc:  # noqa: BLE001
            logger.exception("ths_limit_up 采集失败: %s", exc)
            result["ths_limit_up"] = {"error": str(exc)}

        # 同花顺热点（date=YYYY-MM-DD）
        try:
            rows = adapter.get_ths_hot(date_iso)
            for r in rows:
                r["trade_date"] = date_iso
            result["ths_hot"] = upsert_ths_hot(db, rows)
        except Exception as exc:  # noqa: BLE001
            logger.exception("ths_hot 采集失败: %s", exc)
            result["ths_hot"] = {"error": str(exc)}

        logger.info("涨停四池入库: %s", result)
        return result
    finally:
        db.close()
