# -*- coding: utf-8 -*-
"""业绩披露服务（Beta 4.0 step①）：forecast 业绩预告 / express 业绩快报 拉取+清洗+落库。

口径（铁律）：
- 主源 Tushare `forecast(ann_date=)` / `express(ann_date=)`，**一次调用拿某公告日全市场**（无需逐股，
  实测 2000 积分档支持；forecast 不支持公告日范围批量，故按自然日循环）。
- point-in-time：ann_date = 公告日（可用时点），end_date = 报告期，两者都存；回放只用 ann_date。
- 保留**全部披露**（预告→修正多条），不去重 —— 超预期因子的 point-in-time 语义要求截面日 T
  用 T 当日可见的那次披露，而非后来的更正。

纯函数（_norm_float/_norm_date/build_*_rows）不碰网络与数据库，便于单测（防烧配额）。
"""
from datetime import date, timedelta

import numpy as np

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.financial_disclosure import FinancialExpress, FinancialForecast

logger = get_logger("financial_disclosure", "calc")


# ---------------------------------------------------------------------------
# 纯函数：清洗与转换
# ---------------------------------------------------------------------------

def _norm_float(v) -> float | None:
    """numpy/pandas 的 NaN/Inf → None（SQLite Float 只存 None 表示缺失）。"""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if np.isnan(f) or np.isinf(f):
        return None
    return f


def _norm_date(v) -> str:
    """YYYYMMDD / YYYY-MM-DD → YYYY-MM-DD（容忍空值/坏值）。"""
    s = str(v or "").strip().replace("-", "")
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) >= 8 else ""


# 字段类型分组（Tushare 原始字段名）
FORECAST_FLOAT_FIELDS = (
    "p_change_min", "p_change_max", "net_profit_min", "net_profit_max", "last_parent_net",
)
FORECAST_DATE_FIELDS = ("ann_date", "end_date", "first_ann_date")
FORECAST_STR_FIELDS = ("type", "update_flag")

EXPRESS_FLOAT_FIELDS = (
    "revenue", "operate_profit", "total_profit", "n_income", "total_assets",
    "total_hldr_eqy_exc_min_int", "diluted_eps", "diluted_roe", "yoy_net_profit", "bps",
)
EXPRESS_DATE_FIELDS = ("ann_date", "end_date")
EXPRESS_STR_FIELDS = ("update_flag",)


def build_forecast_rows(records: list[dict]) -> list[dict]:
    """forecast 原始记录 → 规范化落库行（dict）。纯函数，不落库。"""
    rows = []
    for r in records or []:
        ts_code = (r.get("ts_code") or "").strip()
        ed = _norm_date(r.get("end_date"))
        ann = _norm_date(r.get("ann_date"))
        if not ts_code or not ed or not ann:
            continue
        row = {"ts_code": ts_code, "end_date": ed, "ann_date": ann}
        for f in FORECAST_FLOAT_FIELDS:
            row[f] = _norm_float(r.get(f))
        for f in FORECAST_DATE_FIELDS:
            row[f] = _norm_date(r.get(f))
        for f in FORECAST_STR_FIELDS:
            v = r.get(f)
            row[f] = str(v) if v is not None else ""
        rows.append(row)
    return rows


def build_express_rows(records: list[dict]) -> list[dict]:
    """express 原始记录 → 规范化落库行（dict）。纯函数，不落库。"""
    rows = []
    for r in records or []:
        ts_code = (r.get("ts_code") or "").strip()
        ed = _norm_date(r.get("end_date"))
        ann = _norm_date(r.get("ann_date"))
        if not ts_code or not ed or not ann:
            continue
        row = {"ts_code": ts_code, "end_date": ed, "ann_date": ann}
        for f in EXPRESS_FLOAT_FIELDS:
            row[f] = _norm_float(r.get(f))
        for f in EXPRESS_DATE_FIELDS:
            row[f] = _norm_date(r.get(f))
        for f in EXPRESS_STR_FIELDS:
            v = r.get(f)
            row[f] = str(v) if v is not None else ""
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# 落库
# ---------------------------------------------------------------------------

def upsert_forecast(db, rows: list[dict]) -> int:
    """幂等落库：按 (ts_code, end_date, ann_date) 查重，存在则更新，不存在则插入。"""
    n = 0
    for r in rows:
        existing = (
            db.query(FinancialForecast)
            .filter(
                FinancialForecast.ts_code == r["ts_code"],
                FinancialForecast.end_date == r["end_date"],
                FinancialForecast.ann_date == r["ann_date"],
            )
            .first()
        )
        if existing is None:
            db.add(FinancialForecast(**r))
        else:
            for k, v in r.items():
                if k not in ("ts_code", "end_date", "ann_date"):
                    setattr(existing, k, v)
        n += 1
    db.commit()
    return n


def upsert_express(db, rows: list[dict]) -> int:
    """幂等落库：按 (ts_code, end_date, ann_date) 查重，存在则更新，不存在则插入。"""
    n = 0
    for r in rows:
        existing = (
            db.query(FinancialExpress)
            .filter(
                FinancialExpress.ts_code == r["ts_code"],
                FinancialExpress.end_date == r["end_date"],
                FinancialExpress.ann_date == r["ann_date"],
            )
            .first()
        )
        if existing is None:
            db.add(FinancialExpress(**r))
        else:
            for k, v in r.items():
                if k not in ("ts_code", "end_date", "ann_date"):
                    setattr(existing, k, v)
        n += 1
    db.commit()
    return n


# ---------------------------------------------------------------------------
# 拉取
# ---------------------------------------------------------------------------

def _calendar_days(start: str, end: str) -> list[str]:
    """[start, end] 闭区间自然日 YYYY-MM-DD 列表（升序）。"""
    s = _norm_date(start)
    e = _norm_date(end)
    if not s or not e or s > e:
        return []
    out = []
    d = date.fromisoformat(s)
    end_d = date.fromisoformat(e)
    while d <= end_d:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def fetch_forecast_express(start_date: str = "20230101", end_date: str = "", skip_covered: bool = True) -> dict:
    """循环 [start_date, end_date] 每个自然日，按 ann_date 拉 forecast/express 并落库。

    skip_covered=True 时，各自独立跳过「ann_date ≤ 表内 max(ann_date)」的天（增量续跑，
    不重复烧配额）。forecast 与 express 各自记各自的 max —— 某天可能只预告无快报，反之亦然。
    """
    from app.collectors.tushare_adapter import get_adapter

    adapter = get_adapter()
    if adapter is None:
        logger.warning("Tushare 未配置 token，跳过业绩披露拉取")
        return {"skipped": True, "reason": "no_token"}

    if not end_date:
        end_date = date.today().isoformat()
    days = _calendar_days(start_date, end_date)
    if not days:
        return {"days": 0, "forecast_rows": 0, "express_rows": 0}

    db = SessionLocal()
    fc_rows = ex_rows = 0
    try:
        if skip_covered:
            # 用「已覆盖的 ann_date 集合」判跳过（而非 max），否则有历史缺口时 max 会把整段漏掉
            fc_covered = {r[0] for r in db.query(FinancialForecast.ann_date).distinct().all()}
            ex_covered = {r[0] for r in db.query(FinancialExpress.ann_date).distinct().all()}
        else:
            fc_covered = ex_covered = set()

        for d in days:
            if d not in fc_covered:
                recs = adapter.forecast(d)
                if recs:
                    fc_rows += upsert_forecast(db, build_forecast_rows(recs))
                fc_covered.add(d)  # 空日也标记覆盖，续跑不再重拉空日
            if d not in ex_covered:
                recs = adapter.express(d)
                if recs:
                    ex_rows += upsert_express(db, build_express_rows(recs))
                ex_covered.add(d)
        logger.info("业绩披露拉取完成：%d 天，预告 %d 行，快报 %d 行", len(days), fc_rows, ex_rows)
    finally:
        db.close()
    return {"days": len(days), "forecast_rows": fc_rows, "express_rows": ex_rows}
