"""「混合动态策略」3 年回放 CLI —— 调用 `app.quant.hybrid` 生产模块。

分层：
- 本脚本 = 数据加载（kline/环境序列）+ 选股（低量能占位方向）+ 调引擎 + 出报告
- `app.quant.hybrid.run_hybrid` = 混合动态策略引擎（纯函数，回测/模拟/实盘共用）

方向「低量能」为现状占位，2026-09-22 已证其 alpha 大部分是涨停幻觉，
真实方向由进化闭环继续找（见 03-Knowledge/2026-09-22-组合级回测引擎对表验证-*.md）。

只读生产库，不写任何数据。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sqlite3
from collections import defaultdict

import numpy as np
import pandas as pd

from app.quant import metrics as met
from app.quant.hybrid import HybridConfig, run_hybrid
from app.quant.signal import from_confidence

sys.stdout.reconfigure(encoding="utf-8")

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
START = "2024-06-01"
REBAL = 5
TOPN = 20


def _z(s: pd.Series) -> pd.Series:
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0


def load_data() -> tuple[pd.DataFrame, dict[str, str]]:
    """读 K 线 + 算因子 + 环境序列。返回 (k, env_map)。"""
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
    basic["is_st"] = basic["name"].str.contains("ST", case=False, na=False)
    basic["is_bj"] = basic["ts_code"].str.endswith(".BJ")
    keep = set(basic.loc[~basic["is_st"] & ~basic["is_bj"], "ts_code"])

    k = pd.read_sql_query(
        "select ts_code,trade_date,open,high,low,close,pre_close,pct_chg,vol,amount from kline_daily "
        "where trade_date>=? order by ts_code,trade_date",
        con, params=(START,),
    )
    con.close()
    k = k[k["ts_code"].isin(keep)].copy()
    k["r"] = k["pct_chg"] / 100.0
    g = k.groupby("ts_code", sort=False)
    k["cp"] = g["r"].transform(lambda s: (1 + s).cumprod())
    gc = k["cp"].groupby(k["ts_code"])
    k["fwd5"] = gc.shift(-5) / k["cp"] - 1
    k["turn_proxy"] = k["vol"] / g["vol"].transform(lambda s: s.rolling(60).mean())
    k["hist_days"] = g.cumcount()

    mk = k.groupby("trade_date").agg(
        n=("ts_code", "size"),
        up=("r", lambda s: (s > 0).sum()),
        down=("r", lambda s: (s < 0).sum()),
        zt=("r", lambda s: (s >= 0.098).sum()),
        amt=("amount", "sum"),
    ).reset_index()
    mk["updown"] = mk["up"] / mk["down"].replace(0, np.nan)
    mk["amt_chg"] = mk["amt"].pct_change()
    mk["zt_prev"] = mk["zt"].shift(1)

    def label(row):
        if row["updown"] < 0.25 and row["zt"] < 20:
            return "冰点"
        if row["zt"] > 80 and row["updown"] > 2:
            return "高潮"
        if row["updown"] < 0.5 or (row["zt_prev"] and row["zt"] < row["zt_prev"] and row["amt_chg"] < 0):
            return "退潮"
        return "复苏"

    mk["env"] = mk.apply(label, axis=1)
    env_map = dict(zip(mk["trade_date"], mk["env"]))
    return k, env_map


def pick_lowturn(k: pd.DataFrame, rebal_dates) -> dict[str, list[str]]:
    """低量能方向选股（占位）：{rebal_date: [ts_code]}。"""
    picks: dict[str, list[str]] = {}
    for d in rebal_dates:
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= 120)][
            ["ts_code", "turn_proxy", "fwd5"]].dropna()
        if len(snap) < 200:
            continue
        score = _z(-snap["turn_proxy"])
        picks[d] = list(snap.loc[score.nlargest(TOPN).index, "ts_code"])
    return picks


def main():
    print("=== 混合动态策略 3 年回放（app.quant.hybrid 引擎）===\n")
    k, env_map = load_data()
    dates = sorted(k["trade_date"].unique())
    all_rebal = dates[60::REBAL]
    picks = pick_lowturn(k, all_rebal)
    rebal_dates = sorted(picks.keys())  # 只传有效调仓日（样本>=200 的）

    involved = sorted({c for lst in picks.values() for c in lst})
    close_map = defaultdict(dict)
    preclose_map = defaultdict(dict)
    open_map = defaultdict(dict)
    low_map = defaultdict(dict)
    for code in involved:
        sub = k[k["ts_code"] == code]
        close_map[code] = dict(zip(sub["trade_date"], sub["close"]))
        preclose_map[code] = dict(zip(sub["trade_date"], sub["pre_close"]))
        open_map[code] = dict(zip(sub["trade_date"], sub["open"]))
        low_map[code] = dict(zip(sub["trade_date"], sub["low"]))

    signals_by_date = {
        d: [from_confidence("lowturn", c, d, direction=1, confidence=50) for c in codes]
        for d, codes in picks.items()
    }

    r = run_hybrid(dates, signals_by_date, dict(close_map), dict(preclose_map),
                   dict(open_map), dict(low_map), env_map, rebal_dates,
                   cfg=HybridConfig(stop_pct=-0.05, gate="strict"))
    m = met.compute_metrics(r.equity_curve)
    print(f"rebal {r.n_rebal} 期 / 环境闸门空仓 {r.n_gate_skip} 期 / 止损触发 {r.n_stop} 次")
    print(f"总收益 {m['total_return']*100:+.1f}% / 年化 {m['annual_return']*100:+.1f}% / "
          f"最大回撤 {m['max_drawdown']*100:.1f}% / 夏普 {m['sharpe']} / 索提诺 {m['sortino']}")
    print(f"\n【④验证层】净值曲线 + 绩效全集已产出（hybrid 引擎），即「混合动态策略」整体成绩单。")


if __name__ == "__main__":
    main()
