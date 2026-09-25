# -*- coding: utf-8 -*-
"""任务18 P0-2 跑批：KlineDaily → 情绪因子日频序列 + 全市场等权收益（零新源、可回放）。

情绪因子是「全市场单值日频」序列，本模块把原始 K 线聚合成 6 个日频因子序列，
再交给 emotion_factor_ic.rolling_time_series_ic + admission_check 做滚动时序 IC。
纯函数、不碰网络与数据库：输入为 {trade_date: 聚合帧}，输出 {factor_name: {trade_date: value}}。

因子口径（全市场日频单值，均本地 KlineDaily 推导，非乐咕实时）：
  prev_limit_up_avg_pct   赚钱效应 = 昨日涨停股今日平均涨幅%
  prev_limit_down_avg_pct 亏钱效应 = 昨日跌停股今日平均涨幅%（task18 P0-1 新增列同源）
  promotion_rate          1进2 = 今日涨停 ∩ 昨日涨停 / 昨日涨停 * 100
  limit_down_count        跌停家数
  breadth                 涨跌比 = 上涨家数 / (上涨+下跌)
  net_limit_ratio         净涨停占比 = (涨停家数 - 跌停家数) / 当日有效家数

涨跌家数/跌停家数用 KlineDaily 的 pct_chg 与 close/pre_close 推导（乐咕 stock_market_activity_legu
只有实时无历史，回填不可信——见记忆「乐咕无历史接口坑」），故本模块零网络、全历史可回放。
"""
from __future__ import annotations

from collections import namedtuple

from app.services.emotion_service import _detect_limit_down, _detect_limit_up

# 6 个情绪因子名（顺序即跑批输出顺序）
FACTOR_NAMES = (
    "prev_limit_up_avg_pct",    # 赚钱效应
    "prev_limit_down_avg_pct",  # 亏钱效应（新增）
    "promotion_rate",           # 1进2
    "limit_down_count",         # 跌停家数
    "breadth",                  # 涨跌比
    "net_limit_ratio",          # 净涨停占比
)

# 轻量 K 对象（_detect_limit_up/_down 只读 ts_code/close/pre_close）
_K = namedtuple("_K", ["ts_code", "close", "pre_close"])


def build_frames(rows, names: dict[str, str]) -> dict[str, dict]:
    """原始 K 线行 → 按日聚合帧（复用 emotion_service 的涨停/跌停判定，避免复制阈值逻辑）。

    rows: 可迭代的 (ts_code, trade_date, pct_chg, close, pre_close)。
    names: {ts_code: name}（供 ST 5% / 20cm / 30cm 阈值判定）。
    返回 frames[d] = {"pct": {ts_code: pct_chg}, "limit_up": {ts_code}, "limit_down": {ts_code}}。
    """
    frames: dict[str, dict] = {}
    for ts_code, trade_date, pct_chg, close, pre_close in rows:
        if pct_chg is None:
            continue
        f = frames.setdefault(trade_date, {"pct": {}, "limit_up": set(), "limit_down": set()})
        f["pct"][ts_code] = float(pct_chg)
        k = _K(ts_code, close, pre_close)
        name = names.get(ts_code, "") or ""
        if _detect_limit_up(k, name):
            f["limit_up"].add(ts_code)
        if _detect_limit_down(k, name):
            f["limit_down"].add(ts_code)
    return frames


def market_equal_weight_return(frames: dict[str, dict]) -> dict[str, float]:
    """全市场等权日收益 = 当日全市场 pct_chg 均值（基准，零新源）。"""
    out: dict[str, float] = {}
    for d, f in frames.items():
        pcts = f["pct"]
        if pcts:
            out[d] = sum(pcts.values()) / len(pcts)
    return out


def build_emotion_factor_series(frames: dict[str, dict]) -> dict[str, dict[str, float]]:
    """聚合帧 → 6 个情绪因子日频序列 {factor_name: {trade_date: value}}（纯函数）。

    跨日因子（赚钱效应/亏钱效应/1进2）依赖前一交易日的涨停/跌停池，按日期升序滚动计算；
    首日无前一交易日，这三个因子首日置 None。
    """
    dates = sorted(frames)
    series: dict[str, dict[str, float]] = {name: {} for name in FACTOR_NAMES}
    prev_date: str | None = None
    for d in dates:
        f = frames[d]
        n = len(f["pct"])
        up = sum(1 for p in f["pct"].values() if p > 0)
        down = sum(1 for p in f["pct"].values() if p < 0)
        total = up + down
        series["breadth"][d] = (up / total) if total else None
        series["limit_down_count"][d] = len(f["limit_down"])
        series["net_limit_ratio"][d] = ((len(f["limit_up"]) - len(f["limit_down"])) / n) if n else None

        if prev_date is not None:
            pf = frames[prev_date]
            # 赚钱效应：昨日涨停股今日平均涨幅
            ups = [f["pct"][ts] for ts in pf["limit_up"] if ts in f["pct"]]
            series["prev_limit_up_avg_pct"][d] = (sum(ups) / len(ups)) if ups else None
            # 亏钱效应：昨日跌停股今日平均涨幅
            downs = [f["pct"][ts] for ts in pf["limit_down"] if ts in f["pct"]]
            series["prev_limit_down_avg_pct"][d] = (sum(downs) / len(downs)) if downs else None
            # 1进2：今日涨停 ∩ 昨日涨停 / 昨日涨停
            if pf["limit_up"]:
                inter = f["limit_up"] & pf["limit_up"]
                series["promotion_rate"][d] = len(inter) / len(pf["limit_up"]) * 100.0
        prev_date = d
    return series
