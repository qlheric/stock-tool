# -*- coding: utf-8 -*-
"""日频情绪因子的 IC/IR 校验工具（任务18 P0-2 骨架）。

情绪因子是「全市场单值日频」序列（每天一个数），不是截面（每股一个值），
task13 compute_factor_ic 的月度截面 IC 不适用——同一截面日所有股票共用一个因子值，
秩全并列 → Spearman IC 无定义。本模块给日频因子适配**滚动时间序列 IC**：

  forward_returns(daily_pct, horizon)                       → h 日前向累计收益
  rolling_time_series_ic(factor_daily, fwd_ret, window)     → 滚动 IC 序列
  emotion_factor_ic(factor_daily, fwd_by_h, ...)            → ic_summary + admission_check

纯函数、不碰网络与数据库：输入为对齐的 {trade_date: value} dict，输出 IC 汇总 + 准入表。
显著性复用 factor_admission.admission_check（|t|≥2 且 p<0.05 且 1/3/5 日同向才 PASS）。

滚动窗口口径（本骨架默认 window=60）：每个评估日取「最近 window 个交易日」的
(因子值, 前向收益) 做 Spearman rank IC，滚动得到一条 IC 时间序列，再 ic_summary
求均值/标准差/IR/t/p → 准入闸门。这样日频单值因子也有显著性检验，而非全样本 1 个 IC。
"""
from __future__ import annotations

from app.services.factor_admission import admission_check
from app.services.financial_factor_service import ic_summary, spearman_ic


def forward_returns(daily_pct: dict[str, float], horizon: int) -> dict[str, float]:
    """日频涨跌幅序列 → h 日前向累计收益（r_{t+1..t+h} 连乘，比例，非百分数）。

    daily_pct 为 {trade_date: 当日涨跌幅(%)}，日期内部会排序。
    尾部不足 h 日的日期不参与（无完整前向窗口，返回 dict 不含该日）。
    """
    dates = sorted(daily_pct)
    out: dict[str, float] = {}
    for i, d in enumerate(dates):
        j = i + horizon
        if j >= len(dates):
            continue
        acc = 1.0
        for s in range(i + 1, j + 1):
            acc *= 1.0 + daily_pct[dates[s]] / 100.0
        out[d] = acc - 1.0
    return out


def rolling_time_series_ic(
    factor_daily: dict[str, float],
    fwd_ret: dict[str, float],
    window: int,
    min_obs: int = 20,
) -> list[float | None]:
    """滚动时间序列 IC：每个评估日取最近 window 日的 (因子值, 前向收益) 做 Spearman rank IC。

    factor_daily / fwd_ret 为 {trade_date: float}，日期集合会对齐取交集、升序。
    窗口内有效观测数 < min_obs 时该日 IC=None（样本不足宁缺毋滥，对齐 vibe _COVERAGE_MIN）。
    返回与对齐后日期等长的 IC 列表（元素可能为 None）。
    """
    dates = sorted(set(factor_daily) & set(fwd_ret))
    ics: list[float | None] = []
    for i in range(len(dates)):
        lo = max(0, i - window + 1)
        xs: list[float] = []
        ys: list[float] = []
        for d in dates[lo : i + 1]:
            x, y = factor_daily.get(d), fwd_ret.get(d)
            if x is None or y is None:
                continue
            xs.append(float(x))
            ys.append(float(y))
        ics.append(spearman_ic(xs, ys) if len(xs) >= min_obs else None)
    return ics


def emotion_factor_ic(
    factor_daily: dict[str, float],
    fwd_by_h: dict[int, dict[str, float]],
    horizons: tuple[int, ...] = (1, 3, 5),
    window: int = 60,
    min_obs: int = 20,
) -> dict:
    """日频情绪因子滚动时间序列 IC 汇总 + 显著性准入表（任务18 P0-2 骨架）。

    factor_daily: {trade_date: 因子值}（日频市场单值，如 prev_limit_down_avg_pct）
    fwd_by_h:     {h: {trade_date: 前向 h 日收益}}（用 forward_returns 对市场日涨幅序列生成）
    horizons:     待校验的前向窗口（默认 1/3/5 日，对齐 task13）
    window:       滚动窗口交易日数（默认 60）
    min_obs:      窗口内最少有效观测数（默认 20）

    返回 {factor, observations, window, min_obs, horizons: {h: ic_summary},
          admission: admission_check(horizons)}；样本不足返回带 error 的 dict。
    不落库、不跑真实全市场 IC（数据由调用方喂入，本函数纯计算）。
    """
    dates = sorted(set(factor_daily) & set().union(*[set(m) for m in fwd_by_h.values()]))
    if len(dates) < min_obs:
        return {
            "factor": None,
            "error": f"样本不足：对齐后仅 {len(dates)} 日 < min_obs={min_obs}",
            "observations": len(dates),
            "horizons": {},
            "admission": None,
        }

    summaries: dict[int, dict] = {}
    for h in horizons:
        ics = rolling_time_series_ic(factor_daily, fwd_by_h[h], window, min_obs)
        summaries[h] = ic_summary(ics)

    return {
        "factor": None,
        "observations": len(dates),
        "window": window,
        "min_obs": min_obs,
        "horizons": summaries,
        "admission": admission_check(summaries),
    }
