# -*- coding: utf-8 -*-
"""dsh_timing_emotion_check.py —— 「买入时点 × 情绪」预注册复核（2026-12-26 · 只读）

背景：因子 OOS 证伪后（6d92ca4），下一轮转向 12-16 那条更粗的证据：
      回暖档（emotion_score 60–79）买入的 winning_pick 明显更差（20 日 −14.91%、胜率 0%），冰点 +1.10%。
      那条证据 n 小（44 期）、窗口重叠、无显著性检验 ⇒ 这里做**预注册的证伪/确认**。

预注册（跑前写死；见 knowledge/decisions/2026-12-26-买入时点×情绪预注册复核-dsh.md）：
  样本：winning_pick 全部 pick_date（2026-10-15 起，每日 top5），每个选股日先把 5 只等权平均成 1 个观测
        （避免同一日 5 只被当 5 个独立样本）。
  变量：选出日当天的 emotion_score（emotion_daily）与 emotion_intensity（calc_emotion_intensity 离线重算）。
  收益：pick_date 之后 5 / 10 / 20 个交易日 Π(1+pct_chg) − 1（该股自己的 K 线行）。
  分组：高潮≥80 / 回暖 60–79 / 震荡 40–59 / 退潮 25–39 / 冰点 <25（与 12-16 同口径）。
  主检验 H1：20 日平均收益「冰点 − 回暖」> 0；置换检验（打乱日期×分组 10,000 次，单侧）。
  判据（预先写死）：
      - 每组 pick 日数 n ≥ 15 才算「有资格下结论」；否则判「样本不足·无结论（futility）」；
      - 主检验 p < 0.05 且方向为冰点 > 回暖 → 「确认回暖档更差」→ 才提改闸门；
      - 否则 → 「无结论」，**不改闸门、不改仓位**，只登记下次复核的触发条件。
  次检验（仅报告、不据此改任何东西）：intensity < 40（情绪闸门线）vs ≥ 40 的 20 日平均收益差。
  多重检验：主检验只 1 个。5/10/20 日只作描述。
"""
from __future__ import annotations

import sqlite3
import sys
import time
from itertools import combinations  # noqa: F401

import numpy as np
import pandas as pd

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
OUTS = ("5", "10", "20")


def fwd_returns(con) -> pd.DataFrame:
    k = pd.read_sql_query(
        "SELECT ts_code, trade_date, pct_chg FROM kline_daily WHERE trade_date >= '2026-09-01'", con)
    k = k[~k.ts_code.str.endswith(".BJ")].sort_values(["ts_code", "trade_date"])
    k["lr"] = np.log1p(k["pct_chg"] / 100.0)
    for h in (5, 10, 20):
        k["fwd" + str(h)] = (np.exp(k.groupby("ts_code", sort=False)["lr"].transform(
            lambda s, h=h: s.rolling(h).sum().shift(-h))) - 1.0) * 100.0
    return k[["ts_code", "trade_date", "fwd5", "fwd10", "fwd20"]]


def bucket(score: float) -> str:
    if score >= 80:
        return "高潮"
    if score >= 60:
        return "回暖"
    if score >= 40:
        return "震荡"
    if score >= 25:
        return "退潮"
    return "冰点"


def main() -> int:
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    wp = pd.read_sql_query(
        "SELECT pick_date, ts_code, rank FROM winning_pick ORDER BY pick_date, rank", con)
    emo = pd.read_sql_query("SELECT trade_date, emotion_score FROM emotion_daily", con)
    k = fwd_returns(con)

    dates = sorted(wp["pick_date"].unique())
    print("winning_pick 选股日数:", len(dates), dates[0], "→", dates[-1])

    # ---- 情绪强度（离线重算，可能慢） ----
    from app.services.emotion_service import calc_emotion_intensity
    inten = {}
    t0 = time.time()
    for d in dates:
        try:
            r = calc_emotion_intensity(d, live=False)
            inten[d] = None if r is None else float(r.get("intensity"))
        except Exception as exc:  # noqa: BLE001
            print("  intensity ERR", d, type(exc).__name__, str(exc)[:80])
            inten[d] = None
    print("强度计重算完成 %.1fs，非空 %d/%d" % (time.time() - t0, sum(v is not None for v in inten.values()), len(dates)))

    m = wp.merge(emo, left_on="pick_date", right_on="trade_date", how="left")
    m["intensity"] = m["pick_date"].map(inten)
    m = m.merge(k, left_on=["ts_code", "pick_date"], right_on=["ts_code", "trade_date_x"], how="left") \
        if False else m
    kk = k.rename(columns={"trade_date": "pick_date"})
    m = m.merge(kk, on=["ts_code", "pick_date"], how="left")

    # 每个选股日 → 5 只等权平均（1 个观测）
    day = m.groupby("pick_date").agg(
        score=("emotion_score", "first"), intensity=("intensity", "first"),
        fwd5=("fwd5", "mean"), fwd10=("fwd10", "mean"), fwd20=("fwd20", "mean"), n=("ts_code", "size"),
    ).reset_index()
    day["bucket"] = day["score"].apply(lambda x: bucket(float(x)) if pd.notna(x) else "缺")
    print("选股日观测:", len(day), "| 有效 score:", day["score"].notna().sum())

    print("\n=== 分档（每个 pick_date 的 top5 等权）===")
    print("%-4s %3s %9s %10s %10s %10s" % ("档", "n日", "均score", "5日均%", "10日均%", "20日均%"))
    for b in ("高潮", "回暖", "震荡", "退潮", "冰点"):
        s = day[day["bucket"] == b]
        if len(s) == 0:
            continue
        print("%-4s %3d %9.1f %+10.2f %+10.2f %+10.2f" % (b, len(s), s["score"].mean(), s["fwd5"].mean(), s["fwd10"].mean(), s["fwd20"].mean()))
    print("  20日胜率: " + "  ".join("%s=%.0f%%" % (b, 100 * (day[day["bucket"] == b]["fwd20"] > 0).mean()) for b in ("高潮", "回暖", "震荡", "退潮", "冰点") if len(day[day["bucket"] == b])))

    # ---- 主检验：冰点 − 回暖，20 日，日期级置换 ----
    x = day.dropna(subset=["fwd20"])
    g1 = x[x["bucket"] == "回暖"]["fwd20"].values
    g2 = x[x["bucket"] == "冰点"]["fwd20"].values
    print("\n=== 主检验 H1：20日「冰点 − 回暖」 ===")
    print("n(回暖)=%d  n(冰点)=%d" % (len(g1), len(g2)))
    obs = float(g2.mean() - g1.mean()) if len(g1) and len(g2) else float("nan")
    print("均收益：回暖=%+.2f%%  冰点=%+.2f%%  差(冰点−回暖)=%+.2f%%" % (g1.mean(), g2.mean(), obs))

    rng = np.random.default_rng(20261226)
    vals = np.concatenate([g1, g2])
    k1 = len(g1)
    cnt = 0
    for _ in range(10000):
        perm = rng.permutation(vals)
        if perm[k1:].mean() - perm[:k1].mean() >= obs:
            cnt += 1
    p = (cnt + 1) / 10001.0
    print("置换检验（单侧，10,000 次）p = %.4f" % p)

    elig = len(g1) >= 15 and len(g2) >= 15
    if not elig:
        verdict = "样本不足·无结论（futility）：n(回暖)=%d / n(冰点)=%d，预注册门槛每组 ≥15 未达 ⇒ 不改闸门、不改仓位" % (len(g1), len(g2))
    elif obs > 0 and p < 0.05:
        verdict = "确认：回暖档 20 日更差（p=%.4f）→ 可提改闸门" % p
    else:
        verdict = "不通过：方向/显著性不够（差=%+.2f%%, p=%.4f）→ 无结论，不改闸门" % (obs, p)
    print("判定:", verdict)

    # ---- 次检验：强度计 <40 vs ≥40 ----
    y = day.dropna(subset=["fwd20", "intensity"])
    lo = y[y["intensity"] < 40]["fwd20"].values
    hi = y[y["intensity"] >= 40]["fwd20"].values
    print("\n=== 次检验（只报告）：intensity<40 vs ≥40 的 20 日均收益 ===")
    print("n(<40)=%d  mean=%+.2f%%   n(≥40)=%d  mean=%+.2f%%" % (len(lo), lo.mean() if len(lo) else float("nan"), len(hi), hi.mean() if len(hi) else float("nan")))

    print("\n=== 边界（必须点名） ===")
    print("- 只有 %d 个选股日（10-15 起）；20 日窗口彼此重叠；60 日尚无任何样本（最早 10-15 才走了 %d 个交易日）" % (len(dates), 51))
    print("- 12-16 报告里的 20 日 −14.91% 是「回暖档选出的 top5」的小样本均值；这里同口径复核")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
