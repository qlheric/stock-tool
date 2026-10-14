# -*- coding: utf-8 -*-
"""一致预期服务（akshare 同花顺逐股拉取 + 落库快照）。

数据源：`akshare.stock_profit_forecast_ths(symbol, indicator="预测年报净利润")`，
返回 {年度, 预测机构数, 最小值, 均值, 最大值, 行业平均数}，净利润单位 = 亿元。

已知限制（铁律）：一致预期是**当前快照**（分析师预期随时修正，历史不可得）。
⇒ 历史回测的「预告净利 vs 一致预期」超预期有 point-in-time 局限，
   用「预告净利 vs 去年同期（last_parent_net，financial_forecast 已落库）」做历史替代；
   一致预期快照用于实时选股（当天超预期）。
"""
import numpy as np
from datetime import date

from sqlalchemy import func

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.consensus_forecast import ConsensusForecast
from app.models.kline import KlineDaily

logger = get_logger("consensus", "data")


def _sample_pool(db, limit: int) -> list[str]:
    """成交额前 N（一致预期主要覆盖机构覆盖的大盘股）。"""
    latest = db.query(func.max(KlineDaily.trade_date)).scalar()
    rows = (
        db.query(KlineDaily.ts_code)
        .filter(KlineDaily.trade_date == latest, ~KlineDaily.ts_code.like("%.BJ"))
        .order_by(KlineDaily.amount.desc())
        .limit(limit)
        .all()
    )
    return [r[0] for r in rows]


def _norm_float(v) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if np.isnan(f) or np.isinf(f):
        return None
    return f


def build_consensus_rows(records: list[dict], ts_code: str, trade_date: str) -> list[dict]:
    """同花顺一致预期记录 → 落库行（dict）。纯函数，不落库。"""
    rows = []
    for r in records or []:
        year = str(r.get("年度") or "").strip()
        if not year:
            continue
        n_inst = r.get("预测机构数")
        rows.append({
            "ts_code": ts_code,
            "year": year,
            "trade_date": trade_date,
            "forecast_np": _norm_float(r.get("均值")),
            "forecast_np_min": _norm_float(r.get("最小值")),
            "forecast_np_max": _norm_float(r.get("最大值")),
            "n_institution": int(n_inst) if n_inst is not None else None,
        })
    return rows


def upsert_consensus(db, rows: list[dict]) -> int:
    """幂等落库：按 (ts_code, year, trade_date) 查重，存在则更新，不存在则插入。"""
    n = 0
    for r in rows:
        existing = (
            db.query(ConsensusForecast)
            .filter(
                ConsensusForecast.ts_code == r["ts_code"],
                ConsensusForecast.year == r["year"],
                ConsensusForecast.trade_date == r["trade_date"],
            )
            .first()
        )
        if existing is None:
            db.add(ConsensusForecast(**r))
        else:
            for k, v in r.items():
                if k not in ("ts_code", "year", "trade_date"):
                    setattr(existing, k, v)
        n += 1
    db.commit()
    return n


def fetch_consensus(limit: int = 800, snapshot_date: str = "") -> dict:
    """逐股拉取一致预期净利润快照并落库（akshare 同花顺，成交额前 N）。"""
    import akshare as ak

    snapshot_date = snapshot_date or date.today().isoformat()
    db = SessionLocal()
    ok = fail = rows = 0
    try:
        pool = _sample_pool(db, limit)
        logger.info("一致预期拉取：样本池 %d 只（成交额前 %d）", len(pool), limit)
        for i, ts_code in enumerate(pool):
            try:
                df = ak.stock_profit_forecast_ths(
                    symbol=ts_code.split(".")[0], indicator="预测年报净利润"
                )
                if df is not None and not df.empty:
                    rows += upsert_consensus(db, build_consensus_rows(df.to_dict("records"), ts_code, snapshot_date))
                ok += 1
            except Exception as exc:  # noqa: BLE001
                fail += 1
                logger.error("一致预期拉取失败 %s: %s", ts_code, exc)
            if (i + 1) % 100 == 0:
                logger.info("一致预期拉取进度：%d/%d，成功 %d 失败 %d 落库 %d 行",
                            i + 1, len(pool), ok, fail, rows)
        logger.info("一致预期拉取完成：成功 %d 失败 %d 落库 %d 行", ok, fail, rows)
    finally:
        db.close()
    return {"ok": ok, "fail": fail, "rows": rows}
