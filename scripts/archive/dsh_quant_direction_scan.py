"""方向扫描：用组合级引擎（涨停封板建模）测多个因子方向的「真实可成交」alpha。

背景：低量能方向已被证伪（+105.9% 是涨停幻觉，真实 +6.2%）。本脚本把之前只测过
IC 的因子，逐个用组合级引擎（涨停封板开）跑 3 年，看哪个方向在剔除涨停幻觉后
仍有真 alpha。这是「方向进化」的第一步（先扫描、再学习、后接入进化闭环）。

因子（复用 dsh_direction_backtest 口径，全前视安全）：
  - ret20：20 日动量（低=反转）
  - turn_proxy：vol/MA60(vol)（量能）
  - close_pos：60 日位置
  - amt_rel：amount/MA20(amount)（相对成交额）
  - vol20：20 日收益波动

对每个因子测「低分位 top20」与「高分位 top20」两个方向，涨停封板开（真实可成交）。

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


def _z(s):
    sd = s.std(ddof=0)
    return (s - s.mean()) / sd if sd else s * 0


def load_factors() -> pd.DataFrame:
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    basic = pd.read_sql_query("select ts_code,name from stock_basic where is_active=1", con)
    basic["is_st"] = basic["name"].str.contains("ST", case=False, na=False)
    basic["is_bj"] = basic["ts_code"].str.endswith(".BJ")
    keep = set(basic.loc[~basic["is_st"] & ~basic["is_bj"], "ts_code"])

    k = pd.read_sql_query(
        "select ts_code,trade_date,open,close,low,pre_close,pct_chg,vol,amount from kline_daily "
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
    k["ret20"] = k["cp"] / gc.shift(20) - 1
    k["turn_proxy"] = k["vol"] / g["vol"].transform(lambda s: s.rolling(60).mean())
    k["amt_rel"] = k["amount"] / g["amount"].transform(lambda s: s.rolling(20).mean())
    k["close_pos"] = (k["close"] - g["close"].transform(lambda s: s.rolling(60).min())) / \
                     (g["close"].transform(lambda s: s.rolling(60).max()) -
                      g["close"].transform(lambda s: s.rolling(60).min()))
    k["vol20"] = g["r"].transform(lambda s: s.rolling(20).std())
    k["hist_days"] = g.cumcount()
    return k


def factor_ic_series(k, rebal_dates, factors: list[str], window: int = 12) -> dict:
    """因子 IC 时序（动态因子组合的输入，按 AlphaForge：每期按近期 IC 筛因子 + 定权）。

    对每个因子：每期算「因子值 → 下期收益」的横截面 Spearman 秩相关（RankIC），
    再滚动 window 期求均值 = 该因子的近期 IC（用于动态筛选/定权）。
    返回 {factor: {date: rolling_IC}}。
    """
    out: dict[str, dict[str, float]] = {f: {} for f in factors}
    for d in rebal_dates:
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= 120)][
            ["ts_code"] + factors + ["fwd5"]].dropna()
        if len(snap) < 100:
            continue
        for f in factors:
            ic = snap[f].rank().corr(snap["fwd5"].rank())  # Spearman = 秩相关
            if ic is not None and ic == ic:  # 非 NaN
                out[f][d] = float(ic)
    # 滚动均值
    roll: dict[str, dict[str, float]] = {f: {} for f in factors}
    for f in factors:
        ds = sorted(out[f].keys())
        for i, d in enumerate(ds):
            hist = [out[f][x] for x in ds[max(0, i - window + 1):i + 1]]
            roll[f][d] = sum(hist) / len(hist)
    return roll


def dynamic_factor_combo(k, rebal_dates, factors: list[str], top_n: int = 3,
                         window: int = 12) -> dict[str, list[str]]:
    """动态因子组合选股（AlphaForge 简化版）：每期按滚动 IC 取 top_n 个因子，等权合成选股。"""
    ics = factor_ic_series(k, rebal_dates, factors, window=window)
    picks: dict[str, list[str]] = {}
    for d in rebal_dates:
        # 当期各因子的滚动 IC
        avail = {f: ics[f][d] for f in factors if d in ics[f]}
        if not avail:
            continue
        # 按 IC 绝对值取 top_n（IC 可为负——负 IC 因子反向后仍有效，故用 |IC|）
        chosen = sorted(avail.items(), key=lambda kv: -abs(kv[1]))[:top_n]
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= 120)][
            ["ts_code"] + [f for f, _ in chosen] + ["fwd5"]].dropna()
        if len(snap) < 200:
            continue
        # 按 IC 符号定向合成（正 IC 取高值端，负 IC 取低值端）
        score = sum((1 if ic >= 0 else -1) * _z(snap[f]) for f, ic in chosen)
        picks[d] = list(snap.loc[score.nlargest(TOPN).index, "ts_code"])
    return picks


def load_env(k: pd.DataFrame) -> dict[str, str]:
    """市场情绪四态（复用 dsh_env_split_backtest 口径）。"""
    mk = k.groupby("trade_date").agg(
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
    return dict(zip(mk["trade_date"], mk["env"]))


def factor_crowding_test(k, picks, rebal_dates, window: int = 36) -> dict:
    """因子拥挤度验证（MSCI「因子反转」度量的简化版）。

    算每期因子收益 → 滚动 window 期累计收益（拥挤度代理，涨太多 = 拥挤）→
    按累计收益分位分组，看「高拥挤组」的后续收益是否显著更差（验证 MSCI「拥挤→衰减」）。
    """
    # 每期因子收益
    rets: dict[str, float] = {}
    for d in rebal_dates:
        codes = picks.get(d, [])
        if not codes:
            continue
        sub = k[(k["trade_date"] == d) & (k["ts_code"].isin(codes))]["fwd5"].dropna()
        if len(sub):
            rets[d] = float(sub.mean())
    ds = sorted(rets.keys())
    if len(ds) < window + 5:
        return {"n": 0}
    # 滚动累计收益（拥挤度代理）
    rows = []
    for i in range(window, len(ds)):
        hist = [rets[x] for x in ds[i - window + 1:i + 1]]
        cum = 1.0
        for r in hist:
            cum *= (1 + r)
        rows.append({"date": ds[i], "crowd": cum - 1, "next": rets[ds[i]]})
    if not rows:
        return {"n": 0}
    crowds = sorted(r["crowd"] for r in rows)
    n = len(crowds)
    p80 = crowds[int(0.80 * (n - 1))]  # 80 分位（拥挤阈值）
    hi = [r["next"] for r in rows if r["crowd"] > p80]   # 高拥挤组
    lo = [r["next"] for r in rows if r["crowd"] <= p80]  # 非拥挤组
    avg = lambda xs: (sum(xs) / len(xs) * 100) if xs else None
    return {
        "n": n, "p80": p80, "n_hi": len(hi), "n_lo": len(lo),
        "hi_avg": avg(hi), "lo_avg": avg(lo),
        "hi_win": (100.0 * len([x for x in hi if x > 0]) / len(hi)) if hi else None,
        "lo_win": (100.0 * len([x for x in lo if x > 0]) / len(lo)) if lo else None,
    }


def pick_by_factor(k, rebal_dates, factor, high: bool) -> dict[str, list[str]]:
    """按因子取 top20（high=True 取高值端，False 取低值端）。"""
    picks = {}
    for d in rebal_dates:
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= 120)][
            ["ts_code", factor, "fwd5"]].dropna()
        if len(snap) < 200:
            continue
        score = _z(snap[factor]) if high else _z(-snap[factor])
        picks[d] = list(snap.loc[score.nlargest(TOPN).index, "ts_code"])
    return picks


def pick_multi(k, rebal_dates, factor_weights: dict[str, int]) -> dict[str, list[str]]:
    """多因子等权合成选股。factor_weights = {factor: 方向}（+1 取高值端，-1 取低值端）。"""
    picks = {}
    cols = ["ts_code"] + list(factor_weights.keys()) + ["fwd5"]
    for d in rebal_dates:
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= 120)][cols].dropna()
        if len(snap) < 200:
            continue
        score = sum(direction * _z(snap[f]) for f, direction in factor_weights.items())
        picks[d] = list(snap.loc[score.nlargest(TOPN).index, "ts_code"])
    return picks


def run_direction(k, picks, label, gate="off", stop_pct=-0.99, env_map=None) -> dict:
    """用组合级引擎（涨停封板开）跑一个方向。gate/stop 可叠加环境闸门与止损。"""
    dates = sorted(k["trade_date"].unique())
    rebal_dates = sorted(picks.keys())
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
    signals = {
        d: [from_confidence(label, c, d, direction=1, confidence=50) for c in codes]
        for d, codes in picks.items()
    }
    r = run_hybrid(dates, signals, dict(close_map), dict(preclose_map),
                   dict(open_map), dict(low_map), env_map or {}, rebal_dates,
                   cfg=HybridConfig(gate=gate, stop_pct=stop_pct,
                                    max_position_pct=0.10, max_gross_exposure=1.0,
                                    gross_target=1.0))
    m = met.compute_metrics(r.equity_curve)
    return {"label": label, "total": m["total_return"], "mdd": m["max_drawdown"],
            "sharpe": m["sharpe"], "n_rebal": r.n_rebal, "n_stop": r.n_stop,
            "n_gate": r.n_gate_skip, "annual": m["annual_return"], "curve": r.equity_curve}


def main():
    print("=== 方向扫描（组合级引擎·涨停封板开·真实可成交）===\n")
    k = load_factors()
    dates = sorted(k["trade_date"].unique())
    rebal_dates = dates[60::REBAL]

    factors = [
        ("ret20", "20日动量"),
        ("turn_proxy", "量能"),
        ("close_pos", "60日位置"),
        ("amt_rel", "相对成交额"),
        ("vol20", "20日波动"),
    ]
    print(f"{'因子':<12} {'方向':<10} {'调仓':>5} {'累计%':>9} {'回撤%':>8} {'夏普':>6}")
    for factor, label in factors:
        for high, dir_label in ((False, "低值端"), (True, "高值端")):
            picks = pick_by_factor(k, rebal_dates, factor, high)
            r = run_direction(k, picks, f"{label}-{dir_label}")
            print(f"{label:<12} {dir_label:<10} {r['n_rebal']:>5} "
                  f"{r['total']*100:>+9.1f} {r['mdd']*100:>8.1f} {r['sharpe'] or 0:>6.2f}")

    # ---- ret20 反转的完整三件套验证 ----
    env_map = load_env(k)
    rev = pick_by_factor(k, rebal_dates, "ret20", high=False)
    print("\n=== 20日反转（ret20 低值端）三件套逐层叠加 ===")
    print(f"{'配置':<24} {'累计%':>9} {'回撤%':>8} {'夏普':>6} {'止损':>4} {'空仓':>4}")
    for gate, stop, label in (("off", -0.99, "纯反转"),
                              ("strict", -0.99, "+环境闸门"),
                              ("strict", -0.05, "+闸门+止损5%"),
                              ("strict", -0.08, "+闸门+止损8%")):
        r = run_direction(k, rev, f"rev-{label}", gate=gate, stop_pct=stop, env_map=env_map)
        print(f"{label:<24} {r['total']*100:>+9.1f} {r['mdd']*100:>8.1f} "
              f"{r['sharpe'] or 0:>6.2f} {r['n_stop']:>4} {r['n_gate']:>4}")

    # ---- 分年稳健性（向量化：反转 + 闸门，close→close + 涨停封板剔除）----
    print("\n=== 反转 + 闸门 分年稳健性（向量化·涨停封板剔除）===")
    for year in ("2024", "2025", "2026"):
        yr_rebal = [d for d in rebal_dates if d.startswith(year) and d in rev]
        nets = []
        for d in yr_rebal:
            if env_map.get(d) in ("退潮", "冰点"):
                continue
            codes = rev[d]
            sub = k[(k["trade_date"] == d) & (k["ts_code"].isin(codes))][
                ["ts_code", "close", "pre_close", "fwd5"]].dropna(subset=["pre_close", "fwd5"])
            sub["limit_up"] = sub["close"] >= (sub["pre_close"] * 1.10).round(2)
            sub = sub[~sub["limit_up"]]
            if len(sub):
                nets.append(sub["fwd5"].mean() - 0.002)
        if nets:
            nav = np.cumprod(1 + np.array(nets))
            cum = nav[-1] - 1
            mdd = (nav / np.maximum.accumulate(nav) - 1).min()
            print(f"{year}: 调仓 {len(nets)} 期 累计 {cum*100:+.1f}% 回撤 {mdd*100:.1f}%")

    # ---- 多因子组合（反转+低波+缩量 等权合成，+环境闸门，无止损）----
    print("\n=== 多因子组合（等权合成 + 环境闸门 + 无止损）===")
    combos = [
        ({"ret20": -1, "vol20": -1}, "反转+低波"),
        ({"ret20": -1, "amt_rel": -1}, "反转+缩量"),
        ({"ret20": -1, "vol20": -1, "amt_rel": -1}, "反转+低波+缩量"),
    ]
    print(f"{'组合':<16} {'累计%':>9} {'回撤%':>8} {'夏普':>6} {'空仓':>4}")
    for fw, label in combos:
        picks = pick_multi(k, rebal_dates, fw)
        r = run_direction(k, picks, f"multi-{label}", gate="strict", stop_pct=-0.99, env_map=env_map)
        print(f"{label:<16} {r['total']*100:>+9.1f} {r['mdd']*100:>8.1f} "
              f"{r['sharpe'] or 0:>6.2f} {r['n_gate']:>4}")

    # ---- 因子拥挤度验证（MSCI「因子反转」简化版）----
    print("\n=== 因子拥挤度验证（滚动 36 期累计收益分位 → 高拥挤组后续是否更差）===")
    for factor, label in (("ret20", "反转"), ("turn_proxy", "低量能")):
        p = pick_by_factor(k, rebal_dates, factor, high=False)
        c = factor_crowding_test(k, p, rebal_dates)
        if c.get("n"):
            print(f"{label}: 高拥挤组均值 {c['hi_avg']:+.2f}% (胜率 {c['hi_win']:.0f}%) / "
                  f"非拥挤组均值 {c['lo_avg']:+.2f}% (胜率 {c['lo_win']:.0f}%) "
                  f"[阈值 p80={c['p80']*100:+.1f}%, n_hi={c['n_hi']} n_lo={c['n_lo']}]")

    # ---- 动态因子组合（AlphaForge 简化版：每期按滚动 IC 选 top-N 因子 + 定向合成）----
    print("\n=== 动态因子组合（每期按滚动 IC 选因子 + 定向合成，+环境闸门）===")
    factors_pool = ["ret20", "turn_proxy", "vol20", "amt_rel"]
    for top_n in (2, 3, 4):
        p = dynamic_factor_combo(k, rebal_dates, factors_pool, top_n=top_n)
        r = run_direction(k, p, f"dynamic-top{top_n}", gate="strict", stop_pct=-0.99, env_map=env_map)
        print(f"动态 top{top_n}: 累计 {r['total']*100:+.1f}% / 回撤 {r['mdd']*100:.1f}% / "
              f"夏普 {r['sharpe'] or 0:.2f} / 空仓 {r['n_gate']} 期")


if __name__ == "__main__":
    main()
