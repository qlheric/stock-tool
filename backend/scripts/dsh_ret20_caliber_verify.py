# -*- coding: utf-8 -*-
"""0046 验收：ret20 口径修正 —— 除权样本阳性对照 + 无除权阴性对照 + NULL 面。

判据来源：单 §六（DSH 立）。**不引用 Claude 自报读数**，全部本脚本自算。
"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import sqlite3
from urllib.parse import quote

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect(f"file:{quote(DB)}?mode=ro", uri=True)
log = lambda m: print(m, flush=True)  # noqa: E731


def series(ts_code: str, end: str, n: int = 40):
    """取 end 及之前 n 个交易日的 (trade_date, close, pre_close, pct_chg)。"""
    rows = con.execute(
        "SELECT trade_date, close, pre_close, pct_chg FROM kline_daily "
        "WHERE ts_code=? AND trade_date<=? ORDER BY trade_date DESC LIMIT ?",
        (ts_code, end, n),
    ).fetchall()
    return list(reversed(rows))


def old_ret20(rows) -> float | None:
    """旧口径：close[i] / close[i-20] - 1（跨除权日取裸 close）。"""
    if len(rows) < 21:
        return None
    c_now, c_prev = rows[-1][1], rows[-21][1]
    if not c_now or not c_prev:
        return None
    return c_now / c_prev - 1


def new_ret20(rows) -> float | None:
    """新口径：Π(1+pct_chg/100) 累乘 —— 直接调被测函数。"""
    from app.services.direction_filter import compute_ret20

    rs = [x[3] for x in rows[-20:]]
    if any(v is None for v in rs):
        return "含NULL"
    return compute_ret20([v / 100.0 for v in rs], 20)


log("=" * 72)
log("① 阳性对照（构造必然发生）：300803.SZ @ 2026-09-22 —— 自证含除权跳空")
log("=" * 72)
EX, D = "300803.SZ", "2026-09-22"
rows = series(EX, D)
for r in rows[-4:]:
    log(f"   {r[0]}  close={r[1]}  pre_close={r[2]}  pct_chg={r[3]}")
prev_close, today_pre = rows[-2][1], rows[-1][2]
log(f"   → 前一交易日 close={prev_close} / 当日 pre_close={today_pre} "
    f"⇒ 差={None if None in (prev_close, today_pre) else round(today_pre - prev_close, 2)}"
    f"  {'★ 除权跳空成立' if prev_close and today_pre and abs(today_pre - prev_close) > 0.01 else '（无跳空）'}")
o, n = old_ret20(rows), new_ret20(rows)
log(f"   旧口径 close/close[i-20]-1 = {o if isinstance(o, str) else (None if o is None else round(o, 6))}")
log(f"   新口径 compute_ret20       = {n if isinstance(n, str) else (None if n is None else round(n, 6))}")
log(f"   当日 pct_chg = {rows[-1][3]}% （官方口径，以除权参考价为基数）")
if isinstance(o, float) and isinstance(n, float):
    log(f"   ⇒ 旧口径把除权算成暴跌：{o:+.2%} vs 新口径 {n:+.2%}"
        f"  {'★ 符号翻转（正是本单要治的病）' if (o < 0) != (n < 0) else '（未翻转）'}")

log("")
log("=" * 72)
log("② 阴性对照：000002.SZ @ 2026-09-22（区间内无除权 ⇒ 两口径应近似相等）")
log("=" * 72)
rows2 = series("000002.SZ", D)
o2, n2 = old_ret20(rows2), new_ret20(rows2)
log(f"   旧={o2 if isinstance(o2, str) else (None if o2 is None else round(o2, 6))}  "
    f"新={n2 if isinstance(n2, str) else (None if n2 is None else round(n2, 6))}")
if isinstance(o2, float) and isinstance(n2, float):
    log(f"   ⇒ 差 = {n2 - o2:.2e}  {'★ 近似相等（无除权时两口径一致，证明修正未误伤）' if abs(n2 - o2) < 1e-3 else '⚠ 差异偏大，需查'}")

log("")
log("=" * 72)
log("③ §四.1 独立核验：pct_chg 为 NULL 的交易日面（Claude 称窗内 29 行）")
log("=" * 72)
tot = con.execute("SELECT COUNT(*) FROM kline_daily WHERE pct_chg IS NULL").fetchone()[0]
win = con.execute(
    "SELECT COUNT(*) FROM kline_daily WHERE pct_chg IS NULL AND trade_date>='2026-08-01'"
).fetchone()[0]
dates = con.execute(
    "SELECT DISTINCT trade_date FROM kline_daily WHERE pct_chg IS NULL ORDER BY trade_date"
).fetchall()
log(f"   全表 pct_chg IS NULL = {tot} 行；其中 trade_date>='2026-08-01' = {win} 行")
log(f"   涉及交易日 = {[d[0] for d in dates][:12]}{' …' if len(dates) > 12 else ''}")
codes = con.execute(
    "SELECT DISTINCT ts_code FROM kline_daily WHERE pct_chg IS NULL AND trade_date>='2026-08-01'"
).fetchall()
log(f"   涉及股票 = {[c[0] for c in codes][:10]}{' …' if len(codes) > 10 else ''}  （共 {len(codes)} 只）")
log("   ⇒ 这些行若被当 0% 收益参与累乘，会把 ret20 系统性偏小/偏大 —— 待裁，见回执裁定")

log("")
log("=" * 72)
log("④ 验收对象指纹（防事后被覆盖）")
log("=" * 72)
import hashlib

for f in ("app/services/factor_combo_service.py", "app/services/direction_filter.py"):
    p = BACKEND / f
    b = p.read_bytes()
    log(f"   {f:44} {len(b):6} B  md5={hashlib.md5(b).hexdigest()}  "
        f"mtime={dt.datetime.fromtimestamp(p.stat().st_mtime)}")

con.close()
