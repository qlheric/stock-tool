# -*- coding: utf-8 -*-
"""业绩验证因子计算服务（新工程攻坚：必胜股票筛选引擎的因子层）。

从已落库的财报数据算因子（point-in-time 用 ann_date）：
- surprise_yoy  超预期同比 = 业绩预告净利同比 p_change 中值（financial_forecast）
- ocf_to_np     OCF÷净利 = 经营现金流净额 ÷ 净利润（financial_cash_flow）
- contract_liab_yoy 合同负债同比 = 本期/去年同期 - 1（financial_balance_sheet）
- gross_margin_qoq 毛利率环比 = 本期 - 上一报告期（financial_factor.grossprofit_margin）

纯函数（_surprise_yoy/_ratio/_yoy/_qoq）不碰 DB，便于单测。
"""
from __future__ import annotations

import numpy as np

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.financial_disclosure import FinancialForecast
from app.models.financial_statement import FinancialBalanceSheet, FinancialCashFlow
from app.models.financial_factor import FinancialFactor
from app.models.fundamental_factor import FundamentalFactor

logger = get_logger("fundamental_factor", "calc")


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------

def _surprise_yoy(p_change_min, p_change_max) -> float | None:
    """超预期同比 = 预告净利同比 p_change 中值（%）。"""
    if p_change_min is None and p_change_max is None:
        return None
    if p_change_min is None:
        return float(p_change_max)
    if p_change_max is None:
        return float(p_change_min)
    return round((float(p_change_min) + float(p_change_max)) / 2.0, 2)


def _ratio(num, den) -> float | None:
    """比率（分母 0/空守卫）。"""
    if num is None or den is None:
        return None
    if den == 0 or np.isnan(float(den)):
        return None
    return round(float(num) / float(den), 4)


def _yoy(cur, prev) -> float | None:
    """同比增速（%）：(cur/prev - 1) * 100，分母 0/空守卫。"""
    if cur is None or prev is None:
        return None
    if prev == 0 or np.isnan(float(prev)):
        return None
    return round((float(cur) / float(prev) - 1.0) * 100, 2)


def _qoq(cur, prev) -> float | None:
    """环比变化（pp）：cur - prev。"""
    if cur is None or prev is None:
        return None
    return round(float(cur) - float(prev), 2)


def _clip(v, lo, hi) -> float | None:
    """winsorize 截尾（同比爆表治理：基数小时同比会炸到 +2 万 %，clip 到合理区间）。"""
    if v is None:
        return None
    return float(max(lo, min(hi, v)))


# ---------------------------------------------------------------------------
# 计算 + 落库
# ---------------------------------------------------------------------------

def _qidx(end_date: str) -> int:
    """报告期 YYYY-MM-DD → 绝对季度序数（y*4 + 季度 1-4），用于跨期对齐。"""
    y, m = int(end_date[:4]), int(end_date[5:7])
    return y * 4 + (m // 3)


def _load_series(db, model, field: str) -> dict[tuple[str, int], tuple[str, float | None]]:
    """按 (ts_code, 季度序数) 索引读某表的单字段序列。"""
    rows = db.query(model.ts_code, model.end_date, model.ann_date, getattr(model, field)).all()
    out: dict[tuple[str, int], tuple[str, float | None]] = {}
    for ts_code, end_date, ann_date, val in rows:
        out[(ts_code, _qidx(end_date))] = (ann_date, val)
    return out


def compute_fundamental_factors(limit: int | None = None) -> dict:
    """从已落库财报数据算业绩验证因子 + 落库 fundamental_factor。

    单期因子（超预期/OCF÷净利）直接算；跨期因子（合同负债同比/毛利率环比）
    用同一股票的「去年同期 / 上一报告期」对齐（end_date 减一年 / 减一季）。
    """
    db = SessionLocal()
    n = 0
    try:
        # 1) 超预期（financial_forecast 按 ts_code+end_date 取最新 ann_date 那条）
        fc: dict[tuple[str, str], dict] = {}
        for r in db.query(FinancialForecast).all():
            key = (r.ts_code, r.end_date)
            cur = fc.get(key)
            if cur is None or (r.ann_date or "") > (cur.get("ann_date") or ""):
                fc[key] = {"ann_date": r.ann_date, "p_min": r.p_change_min, "p_max": r.p_change_max}

        # 2) OCF÷净利（financial_cash_flow）+ 3) 合同负债（financial_balance_sheet）
        cf = _load_series(db, FinancialCashFlow, "n_cashflow_act")
        cf_np = _load_series(db, FinancialCashFlow, "net_profit")
        cf_capex = _load_series(db, FinancialCashFlow, "c_pay_acq_const_fiolta")
        bs = _load_series(db, FinancialBalanceSheet, "contract_liab")
        bs_ta = _load_series(db, FinancialBalanceSheet, "total_assets")
        gm = _load_series(db, FinancialFactor, "grossprofit_margin")

        for (ts_code, end_date), meta in fc.items():
            ann_date = meta["ann_date"]
            surprise = _surprise_yoy(meta["p_min"], meta["p_max"])

            q = _qidx(end_date)
            ocf = cf.get((ts_code, q), ("", None))[1]
            np_val = cf_np.get((ts_code, q), ("", None))[1]
            ocf_to_np = _ratio(ocf, np_val)

            cl = bs.get((ts_code, q), ("", None))[1]
            cl_prev = bs.get((ts_code, q - 4), ("", None))[1]  # 去年同期（-4 季度）
            cl_yoy = _clip(_yoy(cl, cl_prev), -100.0, 500.0)

            gm_now = gm.get((ts_code, q), ("", None))[1]
            gm_prev = gm.get((ts_code, q - 1), ("", None))[1]  # 上一报告期（-1 季度）
            gm_qoq = _qoq(gm_now, gm_prev)

            capex = cf_capex.get((ts_code, q), ("", None))[1]
            ta = bs_ta.get((ts_code, q), ("", None))[1]
            capex_to_assets = _ratio(capex, ta)

            row = FundamentalFactor(
                ts_code=ts_code, end_date=end_date, ann_date=ann_date,
                surprise_yoy=surprise, gross_margin_qoq=gm_qoq,
                ocf_to_np=ocf_to_np, contract_liab_yoy=cl_yoy,
                capex_to_assets=capex_to_assets,
            )
            # 幂等 upsert
            exist = (
                db.query(FundamentalFactor)
                .filter(
                    FundamentalFactor.ts_code == ts_code,
                    FundamentalFactor.end_date == end_date,
                    FundamentalFactor.ann_date == ann_date,
                )
                .first()
            )
            if exist is None:
                db.add(row)
            else:
                exist.surprise_yoy = surprise
                exist.gross_margin_qoq = gm_qoq
                exist.ocf_to_np = ocf_to_np
                exist.contract_liab_yoy = cl_yoy
                exist.capex_to_assets = capex_to_assets
            n += 1
        db.commit()
        logger.info("业绩验证因子计算完成：%d 行", n)
    finally:
        db.close()
    return {"rows": n}
