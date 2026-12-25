# -*- coding: utf-8 -*-
"""dsh_factor_falsification.py —— 必胜因子「证伪复核」（2026-12-26 · 只读）

背景：A2「真实胜率反调因子权重」被冻结（2026-12-26 老大批）；先回答更底层的问题：
      两个业绩验证因子（毛利率环比 / 合同负债同比）在 60 日 horizon 还有没有**样本外**的预测力？

设计（预注册，见 knowledge/decisions/2026-12-26-因子证伪实验预注册-dsh.md）：
  1) 截面：每月最后一个交易日（月度，~39 个截面，2023-09 → 有 60 日未来收益的最近月末）
  2) 因子：point-in-time —— ann_date <= 截面日 的该 ts_code 最新一条 fundamental_factor 记录
  3) 未来收益：Π(1+pct_chg/100)，截面日之后的 60 个交易日（该股自己的 K 线行）
  4) 指标：Spearman rank IC（跨股票）、IC 均值/IR、稳健 t（Newey-West 粗调：对重叠 60 日窗口按 3 期滞后）、
     十分位/前 N=5 组合的 60 日平均收益 vs 全市场均值（含 0.2% 单边往返成本）
  5) 样本内外：IS = 截面日 <= 2025-06-30；OOS = 截面日 > 2025-06-30
  6) 判据（写死，不能事后改）：
     - 因子在 OOS 的 mean IC > 0 且 |t_NW| >= 2 → 通过「仍有预测力」
     - top5（按 z(gm)+z(cl) 等权）的 OOS 平均 60 日超额（扣 0.2% 成本）> 0 且胜率 > 全市场平均 → 通过「有交易价值」
     - 否则 = 证伪，接受「因子不成立」→ 停止 A2 权重故事
  7) 多重检验：4 个因子都测 → Bonferroni 阈值 0.05/4 = 0.0125
"""
from __future__ import annotations

import sqlite3
import sys
import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
FACTORS = ["gross_margin_qoq", "contract_liab_yoy", "surprise_yoy", "ocf_to_np"]
IS_END = "2025-06-30"
COST = 0.002  # 往返：佣金 0.025%×2 + 印花税 0.05%（卖）+ 滑点 ~0.05%×2 ≈ 0.2%
H = 60


def main() -> int:
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)

    k = pd.read_sql_query(
        "SELECT ts_code, trade_date, pct_chg FROM kline_daily WHERE trade_date >= '2022-12-01'", con)
    k = k[~k.ts_code.str.endswith(".BJ")].copy()
    k = k.sort_values(["ts_code", "trade_date"])
    k["lr"] = np.log1p(k["pct_chg"] / 100.0)
    g = k.groupby("ts_code", sort=False)["lr"]
    # 该股自己之后 60 行的累计对数收益（= 未来 60 个交易日、只数该股自己的 K 线行）
    k["fwd60"] = np.exp(g.transform(lambda s: s.rolling(H).sum().shift(-H))) - 1.0
    k["fwd60"] = k["fwd60"] * 100.0  # %

    dates = sorted(k["trade_date"].unique())
    # 每月最后一个交易日
    s = pd.Series(pd.to_datetime(dates))
    month_end = s.groupby(s.dt.to_period("M")).max().dt.strftime("%Y-%m-%d").tolist()
    # 需要有 60 个未来交易日：用全局交易日索引判断
    idx = {d: i for i, d in enumerate(dates)}
    month_end = [d for d in month_end if idx.get(d, 10**9) + H < len(dates)]

    ff = pd.read_sql_query(
        "SELECT ts_code, ann_date, end_date, %s FROM fundamental_factor" % ",".join(FACTORS), con)
    ff = ff.dropna(subset=["ann_date"]).sort_values(["ts_code", "ann_date", "end_date"])

    rows = []
    for d in month_end:
        snap = ff[ff["ann_date"] <= d].groupby("ts_code").tail(1)
        px = k[k["trade_date"] == d][["ts_code", "fwd60"]].dropna()
        m = snap.merge(px, on="ts_code", how="inner")
        if len(m) < 100:
            continue
        r = {"date": d, "n": len(m), "mkt_fwd60": float(m["fwd60"].mean())}
        for f in FACTORS:
            x = m[[f, "fwd60"]].dropna()
            if len(x) < 100:
                r[f + "_ic"] = np.nan
                continue
            ic = x[f].rank().corr(x["fwd60"].rank())
            r[f + "_ic"] = float(ic)
        # 组合：z(gm)+z(cl) 等权（截尾 1%/99%）
        c = m.dropna(subset=["gross_margin_qoq", "contract_liab_yoy"]).copy()
        if len(c) >= 100:
            for f in ("gross_margin_qoq", "contract_liab_yoy"):
                lo, hi = c[f].quantile(0.01), c[f].quantile(0.99)
                c[f] = c[f].clip(lo, hi)
                c["z_" + f] = (c[f] - c[f].mean()) / (c[f].std() + 1e-12)
            c["score"] = c["z_gross_margin_qoq"] + c["z_contract_liab_yoy"]
            c = c.sort_values("score", ascending=False)
            top5 = c.head(5)["fwd60"]
            top10 = c.head(max(1, int(len(c) * 0.1)))["fwd60"]
            r["top5"] = float(top5.mean())
            r["top5_win"] = float((top5 > 0).mean())
            r["top10pct"] = float(top10.mean())
            r["top5_excess_net"] = r["top5"] - r["mkt_fwd60"] - COST * 100
            r["mkt_win"] = float((c["fwd60"] > 0).mean())
            r["bot10pct"] = float(c.tail(max(1, int(len(c) * 0.1)))["fwd60"].mean())
        rows.append(r)

    df = pd.DataFrame(rows).sort_values("date")
    print("截面数 %d（%s → %s）" % (len(df), df["date"].min(), df["date"].max()))
    print("月度截面 / 样本：IS %d  OOS %d" % ((df["date"] <= IS_END).sum(), (df["date"] > IS_END).sum()))

    def nw_t(x: pd.Series) -> float:
        """粗 Newey-West t（滞后 lag=H/20=3 个截面，处理 60 日窗口重叠）。"""
        x = x.dropna().values
        n = len(x)
        if n < 8:
            return float("nan")
        mu = x.mean()
        e = x - mu
        lag = 3
        g0 = (e ** 2).sum() / n
        v = g0
        for l in range(1, lag + 1):
            gl = (e[l:] * e[:-l]).sum() / n
            v += 2 * (1 - l / (lag + 1)) * gl
        se = np.sqrt(max(v, 1e-18) / n)
        return float(mu / se)

    print("\n=== 单因子 IC（Spearman）===")
    for f in FACTORS:
        col = f + "_ic"
        for tag, sub in (("全部", df), ("IS", df[df["date"] <= IS_END]), ("OOS", df[df["date"] > IS_END])):
            x = sub[col].dropna()
            if len(x) == 0:
                continue
            print("  %-20s %-3s n=%2d  meanIC=%+.4f  std=%+.4f  t_naive=%+.2f  t_NW=%+.2f  IC>0占比=%.0f%%" % (
                f, tag, len(x), x.mean(), x.std(), x.mean() / (x.std() / np.sqrt(len(x)) + 1e-12), nw_t(x),
                100 * (x > 0).mean()))

    print("\n=== 等权 z(gm)+z(cl) top5 组合（60 日持有，成本 0.2%）===")
    for tag, sub in (("全部", df), ("IS", df[df["date"] <= IS_END]), ("OOS", df[df["date"] > IS_END])):
        if len(sub) == 0:
            continue
        print("  %-3s n=%2d  top5=%.2f%% 市场=%.2f%% 超额(毛)=%+.2f%% 超额(净)=%+.2f%%  top5胜率=%.0f%% 市场胜率=%.0f%%" % (
            tag, len(sub), sub["top5"].mean(), sub["mkt_fwd60"].mean(),
            sub["top5_excess_net"].mean() + COST * 100, sub["top5_excess_net"].mean(),
            100 * sub["top5_win"].mean(), 100 * sub["mkt_win"].mean()))
        print("     top10%%=%.2f%%  bot10%%=%.2f%%  多空=%.2f%%" % (sub["top10pct"].mean(), sub["bot10pct"].mean(),
                                                               sub["top10pct"].mean() - sub["bot10pct"].mean()))

    print("\n=== 逐年 top5 超额(净) ===")
    df["year"] = df["date"].str[:4]
    for y, sub in df.groupby("year"):
        print("  %s n=%2d  超额(净)=%+.2f%%" % (y, len(sub), sub["top5_excess_net"].mean()))

    print("\n=== 预注册判据 ===")
    oos = df[df["date"] > IS_END]
    for f in FACTORS:
        x = oos[f + "_ic"].dropna()
        t = nw_t(x) if len(x) >= 8 else float("nan")
        ok = (len(x) > 0 and x.mean() > 0 and abs(t) >= 2)
        print("  [IC] %-20s OOS meanIC=%+.4f t_NW=%+.2f → %s" % (f, x.mean() if len(x) else float("nan"), t,
                                                              "通过" if ok else "不通过"))
    if len(oos) > 0:
        ex = oos["top5_excess_net"].mean()
        win = oos["top5_win"].mean() > oos["mkt_win"].mean()
        print("  [交易] OOS 净超额=%+.2f%%  top5胜率>市场胜率: %s → %s" % (
            ex, win, "通过" if (ex > 0 and win) else "不通过"))
        print("  t_NW(top5_excess_net)=%+.2f" % nw_t(oos["top5_excess_net"]))
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
