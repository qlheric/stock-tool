# -*- coding: utf-8 -*-
"""Tushare 每日交叉校验服务（D9-P1，2026-08-31）。

每日一次（股票列表刷新 21:05 后）：
- check_new_stocks()：Tushare stock_basic 与本地 stock_basic 对比，捕捉 EM 漏掉的新股
- check_valuation(trade_date)：Tushare daily_basic 与本地 valuation_daily 对账，差异>阈值告警

限频约束（免费档全接口 1 次/小时，见 decisions/2026-08-30-tushare-integration.md）：
本服务每个接口每天只调一次，绝不在循环内逐股调用；调用方须按"每日≤1 次"设计。
对比逻辑抽成纯函数，便于不打网络跑单元测试（防烧配额）。
"""
from app.collectors.tushare_adapter import get_adapter
from app.core.logging import get_logger

logger = get_logger("tushare_check", "data")

# 估值对账阈值：相对偏差 |本地-Tushare|/|Tushare| 超过该比例视为异常。
# ponytail: 20% 为合理默认（覆盖 PE/PB 口径差异与脏数据），DSH 复核后可调。
_VAL_THRESHOLD = 0.20


def _diff_stock_lists(local_ts_codes: set, remote_records: list) -> list:
    """对比本地与 Tushare 股票列表，返回本地缺失的股票记录（纯函数）。"""
    return [r for r in remote_records if r.get("ts_code") not in local_ts_codes]


def _diff_valuation(local_map: dict, remote_records: list, threshold: float = _VAL_THRESHOLD) -> list:
    """对账估值：local_map {(ts_code, indicator): value} vs Tushare daily_basic 记录（纯函数）。

    仅比较 Tushare 值有效（非空、>0）且本地有对应值的条目；相对偏差>threshold 收集告警。
    负值（负 PE 等）与 0 值不参与相对偏差对账，避免误报。
    """
    alerts = []
    for r in remote_records:
        ts_code = r.get("ts_code")
        for ind in ("pe_ttm", "pb"):
            tv = r.get(ind)
            if tv is None:
                continue
            try:
                tv = float(tv)
            except (TypeError, ValueError):
                continue
            if tv <= 0:
                continue  # 负 PE / 0 值不适合相对偏差对账
            lv = local_map.get((ts_code, ind))
            if lv is None:
                continue  # 本地缺失不告警（属"补强"范畴，另案处理）
            dev = abs(lv - tv) / abs(tv)
            if dev > threshold:
                alerts.append(
                    {
                        "ts_code": ts_code,
                        "indicator": ind,
                        "local": lv,
                        "tushare": tv,
                        "dev": round(dev, 4),
                    }
                )
    return alerts


def check_new_stocks() -> dict:
    """捕捉 EM 漏掉的新股：Tushare stock_basic 全市场 vs 本地 stock_basic。

    返回 {"missing": [...], "count": N}；未配置 token 或接口空时返回 {"skipped": True, "reason": ...}。
    """
    adapter = get_adapter()
    if adapter is None:
        logger.warning("Tushare 未配置 token，跳过新股交叉校验")
        return {"skipped": True, "reason": "no_token"}

    remote = adapter.stock_basic()
    if not remote:
        logger.warning("Tushare stock_basic 返回空，跳过新股校验")
        return {"skipped": True, "reason": "empty"}

    from app.core.database import SessionLocal
    from app.models.stock import StockBasic

    db = SessionLocal()
    try:
        local_ts_codes = {row[0] for row in db.query(StockBasic.ts_code).all()}
    finally:
        db.close()

    missing = _diff_stock_lists(local_ts_codes, remote)
    if missing:
        logger.warning("Tushare 新股校验：本地缺失 %d 只", len(missing))
    else:
        logger.info("Tushare 新股校验通过，本地无缺失")
    return {"missing": missing, "count": len(missing)}


def check_valuation(trade_date: str) -> dict:
    """每日盘后估值对账：Tushare daily_basic(trade_date) 全市场 vs 本地 valuation_daily。

    返回 {"alerts": [...], "count": N, "local_rows": M}；未配置 token 或接口空时返回 skipped。
    """
    adapter = get_adapter()
    if adapter is None:
        logger.warning("Tushare 未配置 token，跳过估值对账")
        return {"skipped": True, "reason": "no_token"}

    remote = adapter.daily_basic(trade_date)
    if not remote:
        logger.warning("Tushare daily_basic(%s) 返回空，跳过估值对账", trade_date)
        return {"skipped": True, "reason": "empty"}

    from app.core.database import SessionLocal
    from app.models.enhance import ValuationDaily

    db = SessionLocal()
    try:
        rows = (
            db.query(ValuationDaily)
            .filter(
                ValuationDaily.trade_date == trade_date,
                ValuationDaily.indicator.in_(["pe_ttm", "pb"]),
            )
            .all()
        )
        local_map = {(r.ts_code, r.indicator): r.value for r in rows}
    finally:
        db.close()

    alerts = _diff_valuation(local_map, remote)
    if alerts:
        logger.warning("Tushare 估值对账(%s)：%d 条差异>阈值", trade_date, len(alerts))
    else:
        logger.info("Tushare 估值对账(%s)通过", trade_date)
    return {"alerts": alerts, "count": len(alerts), "local_rows": len(local_map)}
