# -*- coding: utf-8 -*-
"""时点宇宙（point-in-time universe）量具 —— 2026-09-20 DSH 立 · 老大拍「甲」

**为什么要有这个模块（产品化的理由）**
  2026-09-20 确证研究面板 `claude_factor_panel_v1.py:64-67` 按「**当前名**含 ST」剔票 = **用未来信息剔票**
  （P0 件 `00-Inbox/AI-Suggestions/2026-09-20-面板前视性幸存者偏差-dsh.md`）。实测两件事：
    ① **绝对水平**：时点宇宙下低分位口径样本外 `+0.856 → −1.128`（Δ −1.985pp/期）；
    ② **择优位置也位移**：N 的样本外最优 **`20` → `100`**；已批的降仓规则被另一条**严格支配**；成交额加权的**符号翻转**。
  ⇒ **今后任何「择优 / 历史预期」都必须在时点宇宙上做**；`panel` 宇宙只能用来**复现历史**。
  ⇒ 本模块把它固化成**一个入口**，避免每个脚本各写一遍（2026-09-20 我为此写出 **4 处**量具自伤）。

**口径（写死，不许在调用侧各自解释）**
  · `panel` 宇宙 = 剔北交所 + 剔「当前名含 ST」＝现行面板口径（**含前视偏差**，只用于复现）
  · `pit`   宇宙 = **只剔北交所** ＝时点宇宙（历史评估 / 择优用）
  · 可交易过滤：`hist_days >= 120` ∧ `close >= 2`
  · 收益一律走 `cp`（`pct_chg` 累乘净值，缺失回退 `close/pre_close-1`）⇒ 除权无假跌，与面板 `ret_60`/`fwd*` 同源

**量具纪律（`AGENTS.md v1.8.32①` / `v1.8.33`）**
  · 本模块自带 `selfcheck()`：**断言** `panel` 与 `pit` 两个宇宙的结果**必须不同**（对照分离性），
    并**回归锚定**到 2026-09-20 实测值（`pit` 样本外 ≈ −1.128 / `panel` ≈ +0.856，容差 0.25pp）。
    —— 任一条不过 ⇒ **量具已失效，不许再拿它出数**。

单位约定：`pct_chg` = **百分数**；内部 `r`/`cp`/收益一律**小数**，仅打印时 ×100。

用法（三行）：
    from dsh_pit_universe import load, universe, run, stats
    df = load()
    a = run(df, universe(df, "pit"))          # ← 历史评估/择优一律用 pit
    print(stats(a)["oos"], len(a))
"""
from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
MIN_HIST = 120
MIN_CLOSE = 2.0

# 2026-09-20 回归锚点（B=pit / A=panel，φ=0、N=20、H=10、等权、成本 0.2%/期、死票 drop）
ANCHOR = {("pit", "oos"): -1.128, ("panel", "oos"): 0.856}
ANCHOR_TOL = 0.25          # 本重建与面板实现的已知缺口（见件㊲：全窗 0.111pp 未闭合）


def load(db: str = DB) -> pd.DataFrame:
    """读 kline_daily + stock_basic，算出 r / cp / hist / ret_60 / 20 日均额 / 20 日波动。"""
    con = sqlite3.connect(db)
    try:
        k = pd.read_sql("select ts_code, trade_date, open, close, pre_close, pct_chg, amount from kline_daily", con)
        ba = pd.read_sql("select ts_code, name from stock_basic", con)
    finally:
        con.close()
    k["trade_date"] = k["trade_date"].astype(str)
    ba["is_st"] = ba["name"].fillna("").str.contains("ST", case=False, na=False)
    ba["is_bj"] = ba["ts_code"].str.endswith(".BJ")
    st = set(ba[ba["is_st"]]["ts_code"])
    bj = set(ba[ba["is_bj"]]["ts_code"])

    k = k.sort_values(["ts_code", "trade_date"], kind="mergesort").reset_index(drop=True)
    g = k.groupby("ts_code", sort=False)
    prev = g["close"].shift(1)
    r = (k["pct_chg"] / 100.0).fillna(k["close"] / k["pre_close"].replace(0, np.nan) - 1)
    k["r"] = r.fillna(k["close"] / prev - 1)
    k["cp"] = g["r"].transform(lambda s: (1 + s.fillna(0)).cumprod())
    g = k.groupby("ts_code", sort=False)
    k["ret_60"] = k["cp"] / g["cp"].shift(60) - 1
    k["hist_days"] = g.cumcount()
    k["amount_20"] = g["amount"].transform(lambda s: s.rolling(20, min_periods=20).mean())
    k["vol_20"] = g["r"].transform(lambda s: s.rolling(20, min_periods=20).std())
    k.attrs["st_codes"], k.attrs["bj_codes"] = st, bj
    return k


def universe(df: pd.DataFrame, kind: str = "pit") -> set:
    """kind='pit'（时点宇宙，历史评估用）｜ 'panel'（现行面板口径，仅复现用）。"""
    codes = set(df["ts_code"].unique())
    if kind in ("pit", "point_in_time"):
        return codes - df.attrs["bj_codes"]
    if kind == "panel":
        return codes - df.attrs["bj_codes"] - df.attrs["st_codes"]
    raise ValueError("kind 必须是 'pit' 或 'panel'，收到 %r" % kind)


def _matrix(df: pd.DataFrame, col: str):
    """行=票（以 close 的行集为准）、列=交易日 —— **统一行集**（否则各列行数不同，会静默广播错）。"""
    base = df.pivot_table(index="ts_code", columns="trade_date", values="close")
    m = df.pivot_table(index="ts_code", columns="trade_date", values=col).reindex(index=base.index)
    return list(base.index), np.array(base.columns), m.to_numpy(float)


def run(df: pd.DataFrame, codes: set, N: int = 20, H: int = 10, phi: int = 0,
        cost: float = 0.20, weight: str = "eq") -> np.ndarray:
    """标准口径：每 H 个交易日建仓一次（相位 phi），取 `ret_60` 最低 N 只，持有 H 日，等权。返回每期净收益（百分数）。"""
    sub = df[df["ts_code"].isin(codes)].copy()
    g = sub.groupby("ts_code", sort=False)
    sub["fwd"] = g["cp"].shift(-H) / sub["cp"] - 1
    base = sub.pivot_table(index="ts_code", columns="trade_date", values="close")
    days = np.array(sorted(base.columns))
    cidx = {c: i for i, c in enumerate(base.index)}
    M = {}
    for c in ("hist_days", "ret_60", "close", "fwd", "amount_20", "vol_20"):
        M[c] = sub.pivot_table(index="ts_code", columns="trade_date", values=c).reindex(index=base.index, columns=days).to_numpy(float)
    mask = np.isin(list(base.index), np.array(sorted(codes)))
    out = []
    for j in range(phi, len(days), H):
        if j + H >= len(days):
            continue
        ok = np.where(mask & (M["hist_days"][:, j] >= MIN_HIST) & (M["close"][:, j] >= MIN_CLOSE)
                      & np.isfinite(M["ret_60"][:, j]))[0]
        if len(ok) < 50:
            continue
        ok = ok[np.argsort(M["ret_60"][ok, j])][:N]          # ← 列索引 j 不可省（2-D 行切片是本件踩过的坑）
        f = M["fwd"][ok, j]
        good = np.isfinite(f)
        if good.sum() < 5:
            continue
        if weight == "eq":
            w = np.ones(good.sum())
        elif weight == "amt":
            a = M["amount_20"][ok, j][good]
            if not np.all(np.isfinite(a)) or a.sum() <= 0:
                continue
            w = a
        else:
            raise ValueError("weight 只支持 'eq' / 'amt'")
        w = w / w.sum()
        out.append(float(np.dot(w, f[good])) * 100.0 - cost)
    return np.array(out)


def tail(a: np.ndarray, frac: float = 0.30) -> np.ndarray:
    return a[-max(1, int(round(len(a) * frac))):]


def stats(a: np.ndarray) -> dict:
    if len(a) == 0:
        return {}
    nav = np.cumprod(1.0 + a / 100.0)
    return dict(n=len(a), all=float(a.mean()), oos=float(tail(a).mean()),
                med=float(np.median(a)), wr=100.0 * float((a > 0).mean()),
                dd=float((nav / np.maximum.accumulate(nav) - 1.0).min() * 100.0))


def selfcheck(verbose: bool = True) -> bool:
    """量具自检：① 两宇宙必须**不同**（v1.8.33 对照分离性）② 回归锚定到 2026-09-20 实测值。"""
    df = load()
    ok = True
    res = {}
    for kind in ("panel", "pit"):
        u = universe(df, kind)
        a = run(df, u)
        res[kind] = stats(a)
        res[kind]["size"] = len(u)
        if verbose:
            print("[%s] 宇宙 %d 只 ｜ 期数 %d ｜ 全窗 %+.3f ｜ 样本外 %+.3f ｜ 回撤 %+.2f ｜ 胜率 %.1f%%" % (
                kind, len(u), res[kind]["n"], res[kind]["all"], res[kind]["oos"], res[kind]["dd"], res[kind]["wr"]))
    # ① 分离性
    same = (res["panel"]["size"] == res["pit"]["size"]) or (abs(res["panel"]["oos"] - res["pit"]["oos"]) < 1e-9)
    print("① 对照分离性（两宇宙结果不得相同）：%s" % ("❌ FAIL" if same else "✅ PASS"))
    ok &= not same
    # ② 回归锚定
    for kind in ("panel", "pit"):
        tgt = ANCHOR[(kind, "oos")]
        got = res[kind]["oos"]
        good = abs(got - tgt) <= ANCHOR_TOL
        print("② 回归锚定 %-5s 样本外 %+.3f（锚 %+.3f，容差 %.2f）：%s" % (
            kind, got, tgt, ANCHOR_TOL, "✅ PASS" if good else "❌ FAIL"))
        ok &= good
    print("⇒ selfcheck %s" % ("✅ 全过" if ok else "❌ 不过 ⇒ 量具已失效，不许拿它出数"))
    return ok


if __name__ == "__main__":
    raise SystemExit(0 if selfcheck() else 1)
