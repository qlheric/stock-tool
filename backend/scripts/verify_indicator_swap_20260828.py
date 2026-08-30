# -*- coding: utf-8 -*-
"""验证 pandas-ta 换库后指标值与旧实现一致（600519 真实K线对比）"""
import numpy as np
import pandas as pd
import sqlite3

from app.indicators.overlap import add_ma as new_add_ma, add_ema as new_add_ema, add_boll as new_add_boll
from app.indicators.momentum import add_macd as new_add_macd
from app.indicators.volume import add_obv as new_add_obv

# ---- 旧实现（内联 numpy 重算，作对照）----
def old_ma(values, n):
    values = np.asarray(values, dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) < n:
        return out
    valid = ~np.isnan(values)
    if not valid.any():
        return out
    first = int(np.argmax(valid))
    for i in range(first + n - 1, len(values)):
        window = values[i - n + 1:i + 1]
        if np.isnan(window).any():
            continue
        out[i] = np.mean(window)
    return out


def old_ema(values, n):
    values = np.asarray(values, dtype=float)
    out = np.full(len(values), np.nan)
    alpha = 2.0 / (n + 1)
    prev = np.nan
    for i, v in enumerate(values):
        if np.isnan(v):
            continue
        prev = v if np.isnan(prev) else alpha * v + (1 - alpha) * prev
        out[i] = prev
    return out


def old_boll(close, n=20, k=2.0):
    mid = old_ma(close, n)
    out = np.full(len(close), np.nan)
    for i in range(n - 1, len(close)):
        window = close[i - n + 1:i + 1]
        if np.isnan(window).any():
            continue
        out[i] = np.std(window, ddof=1)
    return mid, mid + k * out, mid - k * out


def old_macd(close, fast=12, slow=26, signal=9):
    dif = old_ema(close, fast) - old_ema(close, slow)
    dea = old_ema(dif, signal)
    return dif, dea, 2 * (dif - dea)


def old_obv(close, vol):
    out = np.full(len(close), np.nan)
    prev = 0.0
    for i in range(len(close)):
        if np.isnan(close[i]) or np.isnan(vol[i]):
            continue
        if i == 0:
            prev = vol[i]
        else:
            if np.isnan(close[i - 1]):
                continue
            if close[i] > close[i - 1]:
                prev += vol[i]
            elif close[i] < close[i - 1]:
                prev -= vol[i]
        out[i] = prev
    return out


# ---- 取 600519 真实 K 线 ----
conn = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
rows = conn.execute(
    "SELECT trade_date, open, close, high, low, vol FROM kline_daily WHERE ts_code LIKE '600519%' ORDER BY trade_date"
).fetchall()
conn.close()
close = np.array([r[2] for r in rows], dtype=float)
high = np.array([r[3] for r in rows], dtype=float)
low = np.array([r[4] for r in rows], dtype=float)
vol = np.array([r[5] for r in rows], dtype=float)
df = pd.DataFrame({"close": close, "high": high, "low": low, "vol": vol})
print(f"样本: {len(rows)} 根日K（600519）")

# ---- 对比 ----
new_df = df.copy()
new_add_ma(new_df); new_add_ema(new_df); new_add_boll(new_df); new_add_macd(new_df); new_add_obv(new_df)

diffs = []
for n in [5, 10, 20, 60]:
    o = old_ma(close, n)
    diffs.append(("ma" + str(n), np.nanmax(np.abs(o - new_df[f"ma{n}"].to_numpy()))))
for n in [12, 26]:
    o = old_ema(close, n)
    diffs.append(("ema" + str(n), np.nanmax(np.abs(o - new_df[f"ema{n}"].to_numpy()))))
om, ou, ol = old_boll(close)
diffs.append(("boll_mid", np.nanmax(np.abs(om - new_df["boll_mid"].to_numpy()))))
diffs.append(("boll_up", np.nanmax(np.abs(ou - new_df["boll_upper"].to_numpy()))))
diffs.append(("boll_lo", np.nanmax(np.abs(ol - new_df["boll_lower"].to_numpy()))))
od, odea, ohist = old_macd(close)
diffs.append(("macd_dif", np.nanmax(np.abs(od - new_df["macd_dif"].to_numpy()))))
diffs.append(("macd_dea", np.nanmax(np.abs(odea - new_df["macd_dea"].to_numpy()))))
diffs.append(("macd", np.nanmax(np.abs(ohist - new_df["macd"].to_numpy()))))
oobv = old_obv(close, vol)
diffs.append(("obv", np.nanmax(np.abs(oobv - new_df["obv"].to_numpy()))))

all_ok = True
for name, d in diffs:
    ok = d < 1e-6 if name != "obv" else d < 1e-3
    if not ok:
        all_ok = False
    print(f"  {name}: 最大差值 {d:.8f} {'✅' if ok else '❌ 不一致!'}")
print("全部一致 ✅" if all_ok else "存在不一致 ❌")
