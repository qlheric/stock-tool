# -*- coding: utf-8 -*-
"""业绩验证因子 IC/胜率校验（新工程攻坚：必胜股票筛选引擎的因子验证）。

与 financial_factor_service.compute_factor_ic 同源，但两点关键差异：
1. 因子读 fundamental_factor（超预期同比/毛利率环比/OCF÷净利/合同负债同比）；
2. 未来收益用 **Π(1+pct_chg) 累乘**（复权铁律），禁 close 端点比值。

复用 spearman_ic / ic_summary / _month_end_days（financial_factor_service 纯函数）。
"""
from __future__ import annotations

import bisect

import numpy as np

from app.core.database import SessionLocal
from app.models.fundamental_factor import FundamentalFactor
from app.models.kline import KlineDaily
from app.services.financial_factor_service import _month_end_days, ic_summary, spearman_ic

FACTOR_FIELDS = ("surprise_yoy", "gross_margin_qoq", "ocf_to_np", "contract_liab_yoy", "capex_to_assets")


def _fwd_return_pct(pcts: list[float | None], idx: int, h: int) -> float | None:
    """未来 H 日收益（%）= Π(1+pct_chg/100) - 1，用截面日之后 H 个交易日的 pct_chg 累乘。

    pcts 是「与 K 线等长」的 pct_chg（pcts[i] = 第 i 根 bar 相对前一根的涨跌幅）。
    未来 H 日 = 截面日 idx 之后 idx+1..idx+H 的 pct_chg 累乘。
    任一 pct_chg 为 None（停牌/缺失）⇒ 该窗口作废（不把 NULL 当 0）。
    """
    cp = 1.0
    for k in range(idx + 1, idx + h + 1):
        if k >= len(pcts) or pcts[k] is None:
            return None
        cp *= 1.0 + float(pcts[k]) / 100.0
    return (cp - 1.0) * 100.0


def compute_fundamental_ic(
    factor_name: str,
    horizons: tuple[int, ...] = (1, 3, 5),
    min_stocks: int = 20,
    db=None,
) -> dict:
    """对业绩验证因子做 IC/IR 校验（月度截面，point-in-time + Π(1+pct_chg)）。

    返回 {"factor", "cross_sections", "horizons": {h: ic_summary(...)},
          "long_short": {h: 分层收益（top20% - bottom20% 多空）}}。
    """
    if factor_name not in FACTOR_FIELDS:
        return {"factor": factor_name, "error": f"未知因子，应为 {FACTOR_FIELDS}"}
    own_db = db is None
    if db is None:
        db = SessionLocal()
    try:
        rows = db.query(FundamentalFactor).all()
        ts_codes = sorted({r.ts_code for r in rows if getattr(r, factor_name) is not None})
        if not ts_codes:
            return {"factor": factor_name, "error": "无有效因子值"}

        # 每只股票按 ann_date 升序的 (ann_date, value)
        factor_by_ts: dict[str, list[tuple[str, float]]] = {ts: [] for ts in ts_codes}
        for r in rows:
            v = getattr(r, factor_name)
            ann = (r.ann_date or "").strip()
            if v is None or not ann:
                continue
            factor_by_ts[r.ts_code].append((ann, float(v)))
        for ts in ts_codes:
            factor_by_ts[ts].sort(key=lambda p: p[0])

        # K 线：每只股票有序 (trade_date, pct_chg)
        krows = (
            db.query(KlineDaily.ts_code, KlineDaily.trade_date, KlineDaily.pct_chg)
            .filter(KlineDaily.ts_code.in_(ts_codes))
            .all()
        )
        days_by_ts: dict[str, list[str]] = {}
        pct_by_ts: dict[str, list[float | None]] = {}
        for ts, td, pct in krows:
            days_by_ts.setdefault(ts, []).append(td)
            pct_by_ts.setdefault(ts, []).append(pct)
        for ts in list(days_by_ts):
            order = sorted(range(len(days_by_ts[ts])), key=lambda i: days_by_ts[ts][i])
            days_by_ts[ts] = [days_by_ts[ts][i] for i in order]
            pct_by_ts[ts] = [pct_by_ts[ts][i] for i in order]
            if ts not in factor_by_ts or len(days_by_ts[ts]) < max(horizons) + 1:
                del days_by_ts[ts]
                del pct_by_ts[ts]

        all_days = sorted({d for ds in days_by_ts.values() for d in ds})
        cross_days = _month_end_days(all_days)

        ic_by_h: dict[int, list[float | None]] = {h: [] for h in horizons}
        ls_by_h: dict[int, list[float | None]] = {h: [] for h in horizons}
        for d in cross_days:
            for h in horizons:
                xs: list[float] = []
                ys: list[float] = []
                for ts in days_by_ts:
                    days = days_by_ts[ts]
                    idx = bisect.bisect_left(days, d)
                    if idx >= len(days) or days[idx] != d:
                        continue
                    ret = _fwd_return_pct(pct_by_ts[ts], idx, h)
                    if ret is None:
                        continue
                    anns = factor_by_ts[ts]
                    k = bisect.bisect_right([a[0] for a in anns], d) - 1
                    if k < 0:
                        continue
                    xs.append(anns[k][1])
                    ys.append(ret)
                if len(xs) >= min_stocks:
                    ic_by_h[h].append(spearman_ic(xs, ys))
                    ls = _long_short(xs, ys)
                    if ls is not None:
                        ls_by_h[h].append(ls)

        return {
            "factor": factor_name,
            "cross_sections": len(cross_days),
            "min_stocks": min_stocks,
            "horizons": {h: ic_summary(ic_by_h[h]) for h in horizons},
            "long_short_mean": {h: _mean(ls_by_h[h]) for h in horizons},
        }
    finally:
        if own_db:
            db.close()


def _long_short(xs: list[float], ys: list[float]) -> float | None:
    """多空分层收益：因子 top 20% 的未来收益均值 - bottom 20% 均值。"""
    n = len(xs)
    k = max(1, n // 5)
    order = sorted(range(n), key=lambda i: xs[i])
    top = [ys[i] for i in order[-k:]]
    bot = [ys[i] for i in order[:k]]
    if not top or not bot:
        return None
    return float(np.mean(top) - np.mean(bot))


def _mean(vals: list[float | None]) -> float | None:
    vals = [v for v in vals if v is not None]
    return float(np.mean(vals)) if vals else None
