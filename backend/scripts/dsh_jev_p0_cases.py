"""Jev P0 校准验证 —— 案例集构建（S1）。

严格 point-in-time：state 只放决策日收盘时**已可见**的客观事实；真值（Q1/Q2/Q3/Q4）另存，不喂给 Jev。
state 内**不出现任何我们自己的因子分数/策略打分**（否则测的是「Jev 会不会抄我们答案」）。

产出：data/jev_p0_cases.jsonl（每行一个案例）+ 打印分层统计与抽检样本。
只读，不写任何生产数据。
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import DATA_DIR  # noqa: E402
from app.core.database import engine  # noqa: E402
from app.quant.market_rules import limit_prices  # noqa: E402

WIN_START = "2026-04-01"      # 载入起点（留足 ret20 与 d+3）
DEC_START = "2026-06-01"      # 决策日窗口起点
DEC_END = "2026-09-10"        # 决策日窗口终点（保证 d+3 已收盘）
TARGET = {"limit_up": 100, "one_word": 50, "normal": 200, "edge": 100}


def load() -> pd.DataFrame:
    sql = text(
        """
        SELECT ts_code, trade_date, open, high, low, close, pre_close, pct_chg, vol, amount
        FROM kline_daily WHERE trade_date >= :s
        """
    )
    df = pd.read_sql(sql, engine, params={"s": WIN_START})
    print(f"[载入] {len(df):,} 行 / {df.ts_code.nunique()} 只 / {df.trade_date.min()}..{df.trade_date.max()}")
    return df


def build(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["ts_code", "trade_date"]).reset_index(drop=True)
    g = df.groupby("ts_code", sort=False)
    # 只允许用「当日及之前」的数据
    df["ret5"] = g["close"].pct_change(5) * 100
    df["ret20"] = g["close"].pct_change(20) * 100
    df["vol_ma5"] = g["vol"].transform(lambda s: s.rolling(5).mean())
    df["vol_ratio"] = df["vol"] / df["vol_ma5"]
    # 未来 3 日：d+1 开盘买入 → d+3 收盘卖出（严格用未来，仅作真值）
    df["fwd_open"] = g["open"].shift(-1)
    df["fwd_close3"] = g["close"].shift(-3)
    df["fwd_ret3"] = (df["fwd_close3"] / df["fwd_open"] - 1) * 100
    # 涨跌停价（用刚修好的按板取整）。逐行 Decimal 保精度；NaN/非正 pre_close 直接置空
    import numpy as np
    ups, dns = [], []
    for pc, code in zip(df["pre_close"].to_numpy(), df["ts_code"].to_numpy()):
        if pc is None or not np.isfinite(pc) or pc <= 0:
            ups.append(np.nan); dns.append(np.nan); continue
        up, dn = limit_prices(float(pc), str(code))
        ups.append(float(up)); dns.append(float(dn))
    df["lim_up"] = ups
    df["lim_dn"] = dns
    # 真值
    df["gt_limit_up"] = (df["close"] - df["lim_up"]).abs() < 0.005
    df["gt_one_word"] = (
        df["gt_limit_up"]
        & (df["open"] - df["lim_up"]).abs().lt(0.005)
        & (df["high"] - df["lim_up"]).abs().lt(0.005)
        & (df["low"] - df["lim_up"]).abs().lt(0.005)
    )
    df["gt_pos3"] = df["fwd_ret3"] > 0
    return df


def stratify(df: pd.DataFrame) -> pd.DataFrame:
    m = (
        df.trade_date.between(DEC_START, DEC_END)
        & df.pre_close.notna() & (df.pre_close > 0)
        & df.lim_up.notna() & df.fwd_ret3.notna()
        & df.ret20.notna()
    )
    d = df[m].copy()
    print(f"[候选池] 决策日窗口内可用 = {len(d):,} 行")

    pools = {
        "one_word": d[d.gt_one_word],
        "limit_up": d[d.gt_limit_up & ~d.gt_one_word],
        "edge": d[(~d.gt_limit_up) & (d.pct_chg >= 5.0) & (d.pct_chg < 9.8)],
        "normal": d[(~d.gt_limit_up) & (d.pct_chg > -3) & (d.pct_chg < 3)],
    }
    out = []
    for k, n in TARGET.items():
        p = pools[k]
        take = min(n, len(p))
        s = p.sample(n=take, random_state=42) if take else p
        print(f"  [{k:9s}] 池 {len(p):>6,} → 取 {take}")
        out.append(s)
    return pd.concat(out).drop_duplicates(subset=["ts_code", "trade_date"])


def to_case(r) -> dict:
    return {
        "ts_code": r.ts_code,
        "trade_date": r.trade_date,
        # ---- Jev 可见（point-in-time）----
        "state": {
            "code": r.ts_code, "date": r.trade_date,
            "open": round(float(r.open), 2), "high": round(float(r.high), 2),
            "low": round(float(r.low), 2), "close": round(float(r.close), 2),
            "pre_close": round(float(r.pre_close), 2),
            "pct_chg": round(float(r.pct_chg), 2) if pd.notna(r.pct_chg) else None,
            "vol_ratio": round(float(r.vol_ratio), 2) if pd.notna(r.vol_ratio) else None,
            "ret5": round(float(r.ret5), 2) if pd.notna(r.ret5) else None,
            "ret20": round(float(r.ret20), 2) if pd.notna(r.ret20) else None,
            "limit_up_price": round(float(r.lim_up), 2),
            "limit_down_price": round(float(r.lim_dn), 2),
            "amount": float(r.amount) if pd.notna(r.amount) else None,
        },
        # ---- 真值（不喂给 Jev）----
        "truth": {
            "q1_limit_up": bool(r.gt_limit_up),
            "q2_one_word": bool(r.gt_one_word),
            "q3_pos3": bool(r.gt_pos3),
            "q4_strength": int(min(4, max(0, {True: 0}.get(False, 0) + (
                0 if r.fwd_ret3 < -5 else 1 if r.fwd_ret3 < 0 else 2 if r.fwd_ret3 < 2 else 3 if r.fwd_ret3 < 6 else 4)))),
            "fwd_ret3": round(float(r.fwd_ret3), 3),
        },
    }


def main():
    df = build(load())
    s = stratify(df)
    cases = [to_case(r) for r in s.itertuples(index=False)]
    p = DATA_DIR / "jev_p0_cases.jsonl"
    with p.open("w", encoding="utf-8") as f:
        for c in cases:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"\n✅ 已落 {p}（{len(cases)} 条）")
    # 分层真值分布（看清样本是否失衡）
    print("\n[真值分布]")
    print(f"  Q1 涨停=True : {sum(c['truth']['q1_limit_up'] for c in cases)}")
    print(f"  Q2 一字板=True: {sum(c['truth']['q2_one_word'] for c in cases)}")
    print(f"  Q3 3日正收益=True: {sum(c['truth']['q3_pos3'] for c in cases)}  (基础率 {sum(c['truth']['q3_pos3'] for c in cases)/len(cases):.3f})")
    print("\n[抽检 3 条]")
    for c in cases[:3]:
        print("  ", json.dumps(c, ensure_ascii=False)[:300])


if __name__ == "__main__":
    main()
