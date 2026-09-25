"""量化引擎对表验证：用新引擎逐日持仓模拟，复现原研究「方向对照组合回测」结论。

原研究（`stock-tool/scripts/dsh_direction_backtest.py`，DSH 亲验 v2）结论：
  D 低量能(z(-turn_proxy) top20) 累计 +105.9% / 回撤 -24.2% / 盈亏比 1.37
  B 追涨(z(+turn_proxy) top20)    累计 -86.5%  / 回撤 -86.1% / 盈亏比 1.28

口径对齐原研究：
  - 周频调仓（每 5 交易日），等权 20 只，close→close（调仓日收盘买、下一调仓日收盘卖）
  - 剔除 ST / 北交所；hist_days>=120 预热；snapshot 不足 200 只跳过该调仓日
  - 信号：rebal 日按 z(±turn_proxy) 取 top20，等权

新引擎差异（必须说明）：
  - 逐日持仓模拟 + 资金曲线 + 不可变账本（原研究是向量化、每期独立）
  - A 股真实成本（佣金万2.5+印花税万5+过户费+滑点）——原研究是固定双向 0.2%

对表判据：D 应显著跑赢 B，且 D 累计收益在 +100% 量级、B 深亏。方向对、量级对 = 引擎无前视、口径正确。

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
from app.quant.engine import run_cycle
from app.quant.ledger import Ledger
from app.quant.signal import from_confidence

sys.stdout.reconfigure(encoding="utf-8")

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
START = "2024-06-01"
REBAL = 5
TOPN = 20


def _z(s: pd.Series) -> pd.Series:
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0


def load_factor_frame() -> pd.DataFrame:
    """读 K 线 + 算因子，返回含 ts_code/trade_date/close/pre_close/turn_proxy/hist_days 的 DataFrame。"""
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
    basic["is_st"] = basic["name"].str.contains("ST", case=False, na=False)
    basic["is_bj"] = basic["ts_code"].str.endswith(".BJ")
    keep = set(basic.loc[~basic["is_st"] & ~basic["is_bj"], "ts_code"])

    k = pd.read_sql_query(
        "select ts_code,trade_date,open,close,pre_close,pct_chg,vol from kline_daily "
        "where trade_date>=? order by ts_code,trade_date",
        con, params=(START,),
    )
    con.close()
    k = k[k["ts_code"].isin(keep)].copy()
    k["r"] = k["pct_chg"] / 100.0
    g = k.groupby("ts_code", sort=False)
    k["cp"] = g["r"].transform(lambda s: (1 + s).cumprod())
    gc = k["cp"].groupby(k["ts_code"])
    k["fwd5"] = gc.shift(-5) / k["cp"] - 1  # 前向 5 日收益（对齐原研究）
    k["turn_proxy"] = k["vol"] / g["vol"].transform(lambda s: s.rolling(60).mean())
    k["hist_days"] = g.cumcount()
    return k


def all_rebal_picks(k: pd.DataFrame, kind: str) -> dict[str, list[str]]:
    """一次性算出所有 rebal 日的 top20 选股：{rebal_date: [ts_code]}。

    对齐原研究：snap 含 turn_proxy + fwd5，dropna() 会排除「未来 5 日无数据」的
    停牌/退市/新上市股（原研究口径；虽含轻微前视，但对表必须一致）。
    """
    dates = sorted(k["trade_date"].unique())
    rebal_dates = dates[60::REBAL]
    picks: dict[str, list[str]] = {}
    for d in rebal_dates:
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= 120)][
            ["ts_code", "turn_proxy", "fwd5"]].dropna()
        if len(snap) < 200:
            continue
        score = _z(-snap["turn_proxy"]) if kind == "lowturn" else _z(snap["turn_proxy"])
        picks[d] = list(snap.loc[score.nlargest(TOPN).index, "ts_code"])
    return picks


def replay(kind: str) -> dict:
    k = load_factor_frame()
    picks = all_rebal_picks(k, kind)

    # 只对"所有可能持仓的 code"构建 O(1) 快照（close/pre_close），避免循环内 pandas 过滤
    involved = sorted({c for lst in picks.values() for c in lst})
    close_map: dict[str, dict[str, float]] = defaultdict(dict)
    preclose_map: dict[str, dict[str, float]] = defaultdict(dict)
    for code in involved:
        sub = k[k["ts_code"] == code]
        close_map[code] = dict(zip(sub["trade_date"], sub["close"]))
        preclose_map[code] = dict(zip(sub["trade_date"], sub["pre_close"]))

    dates = sorted(k["trade_date"].unique())
    rebal_set = set(picks.keys())

    ledger = Ledger(1_000_000)
    equity_curve: list[float] = []
    last_close: dict[str, float] = {}  # 停牌 ffill：估值视图用最近非停牌 close
    n_rebal = 0

    def _isnan(v):
        return v is None or (isinstance(v, float) and np.isnan(v))

    for date in dates:
        codes = picks.get(date, []) if date in rebal_set else []
        need = set(ledger.positions.keys()) | set(codes)

        # 更新 last_close（当日有实际 close 的）
        for code in need:
            c = close_map.get(code, {}).get(date)
            if not _isnan(c):
                last_close[code] = float(c)

        # 构建 prices（持仓停牌用 ffill 估值；信号股停牌跳过）
        prices: dict[str, float] = {}
        pre_closes: dict[str, float] = {}
        for code in need:
            c = close_map.get(code, {}).get(date)
            if _isnan(c):
                if code in ledger.positions and code in last_close:
                    prices[code] = last_close[code]  # 停牌持仓：ffill 估值
                continue
            prices[code] = float(c)
            pc = preclose_map.get(code, {}).get(date)
            if not _isnan(pc):
                pre_closes[code] = float(pc)

        if date not in rebal_set:
            equity_curve.append(float(ledger.equity(prices)) if prices else
                                (equity_curve[-1] if equity_curve else 1_000_000.0))
            continue

        # 调仓日：清旧换新（close→close）；信号股只取当日有实际 close 的（停牌不买入）
        n_rebal += 1
        signals = [from_confidence("lowturn" if kind == "lowturn" else "chase",
                                   code, date, direction=1, confidence=50)
                   for code in codes if not _isnan(close_map.get(code, {}).get(date))]
        rec = run_cycle(date, signals, prices, pre_closes, ledger,
                        max_position_pct=0.10, max_gross_exposure=1.0,
                        gross_target=1.0, apply_cost=True)
        equity_curve.append(rec.equity)

    m = met.compute_metrics(equity_curve)
    return {"kind": kind, "n_rebal": n_rebal, "metrics": m}


def main():
    print("=== 新引擎对表验证：D 低量能 vs B 追涨（逐日持仓模拟 + A股真实成本）===\n")
    for kind, label in (("lowturn", "D 低量能"), ("chase", "B 追涨")):
        r = replay(kind)
        m = r["metrics"]
        print(f"{label}: 调仓 {r['n_rebal']} 期 / 总收益 {m['total_return']*100:+.1f}% / "
              f"年化 {m['annual_return']*100:+.1f}% / 最大回撤 {m['max_drawdown']*100:.1f}% / "
              f"夏普 {m['sharpe']}")
    print("\n原研究结论（向量化、固定双向 0.2% 成本）：D +105.9%/-24.2% · B −86.5%/−86.1%")
    print("对表判据：D 显著跑赢 B，且 D 累计在 +100% 量级、B 深亏 ⇒ 引擎无前视、口径正确。")


if __name__ == "__main__":
    main()
