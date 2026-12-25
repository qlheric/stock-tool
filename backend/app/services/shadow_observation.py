# -*- coding: utf-8 -*-
"""影子观察验证（实盘前的 paper tracking 闭环）。

每天盘后：对 winning_pick 里「已满 60 日」的历史 top5，算 60 日收益（Π(1+pct_chg)），
累计真实胜率（正收益）+ 跑赢基准（lift），供决策台显示「长线必胜候选到底准不准」。

铁律：收益 Π(1+pct_chg)、pick_date 次日买入口径、基准 = 同期全市场正收益率。
"""
from __future__ import annotations

import numpy as np

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.models.winning_pick import WinningPick

logger = get_logger("shadow_observation", "calc")

H = 60  # 必胜候选的 alpha horizon（60 日）


def _fwd_return(db, ts: str, d: str, h: int) -> float | None:
    """d 次日起持有 h 日的收益（%），Π(1+pct_chg)。"""
    rows = db.query(KlineDaily.trade_date, KlineDaily.pct_chg).filter(
        KlineDaily.ts_code == ts, KlineDaily.trade_date > d
    ).order_by(KlineDaily.trade_date).limit(h).all()
    if len(rows) < h:
        return None
    cp = 1.0
    for _, pct in rows:
        if pct is None:
            return None
        cp *= 1.0 + float(pct) / 100.0
    return (cp - 1.0) * 100.0


def _market_win_rate(db, pick_dates: list[str], h: int, sample: int = 500) -> float | None:
    """同期全市场基准：抽样 sample 只股票在 pick_dates 的 60 日收益正收益率（%）。

    2026-12-26（b49）：原写法 `distinct(ts_code).limit(500)` **没有 ORDER BY** ⇒ SQLite 按 rowid
    取最先出现的 500 只，样本随表序变化、不可复现，lift 不可信。改为 `ORDER BY ts_code` 固定样本
    （仍非市值加权、非随机抽样 —— 只修「不可复现」，基准质量的口径问题另议）。
    """
    codes = [r[0] for r in db.query(KlineDaily.ts_code).distinct().order_by(KlineDaily.ts_code).limit(sample).all()]
    rets = []
    for ts in codes:
        for d in pick_dates:
            r = _fwd_return(db, ts, d, h)
            if r is not None:
                rets.append(r)
    if not rets:
        return None
    return float(np.mean(np.asarray(rets) > 0)) * 100


def compute_shadow_observation(db=None) -> dict:
    """算历史 top5 的 60 日收益 + 累计胜率 + 跑赢基准。"""
    own_db = db is None
    if db is None:
        db = SessionLocal()
    try:
        picks = db.query(WinningPick).all()
        # 每个 pick_date 取 top5（rank ≤ 5）
        by_date: dict[str, list] = {}
        for p in picks:
            by_date.setdefault(p.pick_date, []).append(p)

        samples = []
        for d, items in by_date.items():
            for it in items:
                r = _fwd_return(db, it.ts_code, d, H)
                if r is not None:
                    samples.append({"pick_date": d, "ts_code": it.ts_code, "name": it.name, "ret": r})

        if not samples:
            return {"samples": 0, "win_rate": None, "lift": None, "mean_ret": None, "detail": []}

        rets = np.asarray([s["ret"] for s in samples])
        win_rate = float(np.mean(rets > 0)) * 100
        mean_ret = float(np.mean(rets))

        # 基准：同期全市场抽样 60 日收益正收益率
        pick_dates = sorted(by_date.keys())
        mkt_win = _market_win_rate(db, pick_dates, H)
        lift = (win_rate - mkt_win) if mkt_win is not None else None

        return {
            "samples": len(samples),
            "win_rate": round(win_rate, 1),
            "lift": round(lift, 1),
            "mean_ret": round(mean_ret, 2),
            "horizon": H,
            "detail": [{"pick_date": s["pick_date"], "ts_code": s["ts_code"], "name": s["name"], "ret": round(s["ret"], 2)}
                       for s in samples],
        }
    finally:
        if own_db:
            db.close()
