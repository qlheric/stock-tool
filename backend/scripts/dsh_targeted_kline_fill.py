# -*- coding: utf-8 -*-
"""定向补缺：只补「今日 kline_daily 缺失」的股票（绕过 90 分钟全表扫描）。

动机（2026-09-24 断网夜）：补拉按代码顺序从头扫，而缺口全在列表末尾（688xxx/920xxx），
中途一断就从头再来 ⇒ 结构性永远扫不到缺口。本脚本只针对缺口，且**把 688/920 排在前面**
（它们是 100% 缺失的板块，也是「到底拿不拿得到」的关键实验）。

只调 app 自己的 `update_daily_kline(symbol=...)`；幂等，可重复跑。
"""
import datetime as dt
import os
import sqlite3
import sys
import time

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)
DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
T = dt.date.today().isoformat()
T0 = time.time()


def coverage():
    con = sqlite3.connect(DB, uri=True)
    n = con.execute("SELECT count(*) FROM kline_daily WHERE trade_date=?", (T,)).fetchone()[0]
    con.close()
    return n


def missing():
    con = sqlite3.connect(DB, uri=True)
    have = {r[0] for r in con.execute("SELECT ts_code FROM kline_daily WHERE trade_date=?", (T,))}
    act = [r[0] for r in con.execute("SELECT ts_code FROM stock_basic WHERE is_active=1")]
    con.close()
    return [c for c in act if c not in have]


def rank(code: str) -> int:
    p = code.split(".")[0]
    if p.startswith(("688", "689")):
        return 0          # 科创板优先（100% 缺失）
    if code.endswith(".BJ"):
        return 1          # 北交所
    return 2


print("开始刻 =", dt.datetime.now().strftime("%H:%M:%S"), flush=True)
c0 = coverage()
miss = missing()
miss.sort(key=lambda c: (rank(c), c))
print("今日 K 线 = {}  缺口 = {}".format(c0, len(miss)), flush=True)
from collections import Counter  # noqa: E402
print("缺口分布 =", dict(Counter(
    "科创" if c.split(".")[0].startswith(("688", "689")) else ("北交" if c.endswith(".BJ") else "其他")
    for c in miss)), flush=True)

from app.services.fetch_service import update_daily_kline  # noqa: E402

ok = fail = 0
batch = 0
for i, code in enumerate(miss, 1):
    sym = code.split(".")[0]
    try:
        update_daily_kline(symbol=sym, incremental_days=5)
        ok += 1
    except Exception as e:  # noqa: BLE001
        fail += 1
        if fail <= 5:
            print("  ! {} {}: {}".format(code, type(e).__name__, str(e)[:80]), flush=True)
    if i % 25 == 0:
        cur = coverage()
        el = (time.time() - T0) / 60
        rate = (i) / el if el else 0
        eta = dt.datetime.now() + dt.timedelta(minutes=(len(miss) - i) / rate) if rate else None
        print("  [{}/{}] {} 今日K线={} (+{}) 速率={:.1f}只/分 ETA={}".format(
            i, len(miss), dt.datetime.now().strftime("%H:%M:%S"), cur, cur - c0, rate,
            eta.strftime("%H:%M") if eta else "-"), flush=True)
        batch += 1

c1 = coverage()
print("\n结束刻 =", dt.datetime.now().strftime("%H:%M:%S"), flush=True)
print("调用成功={} 异常={}".format(ok, fail), flush=True)
print("今日 K 线: {} -> {}  (+{})".format(c0, c1, c1 - c0), flush=True)
left = missing()
print("剩余缺口 = {}  分布 = {}".format(len(left), dict(Counter(
    "科创" if c.split(".")[0].startswith(("688", "689")) else ("北交" if c.endswith(".BJ") else "其他")
    for c in left))), flush=True)
