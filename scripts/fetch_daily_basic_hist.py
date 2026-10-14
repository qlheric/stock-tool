# -*- coding: utf-8 -*-
"""每日增量拉 daily_basic（circ_mv/turnover_rate）落 daily_basic_hist，供影子策略用。

与 S1 的手动全量拉不同，本脚本**增量**：只拉 daily_basic_hist 已覆盖日期之后、kline 已有的交易日。
免费档 daily_basic 1 次/小时，每日盘后拉 1 次足够（2000 分档 0.5s/次）。
"""
from __future__ import annotations

import sqlite3
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, r"G:\workagent1\stock-tool\backend")

from app.collectors.tushare_adapter import get_adapter  # noqa: E402

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect(DB)
cur = con.cursor()

cur.execute("""CREATE TABLE IF NOT EXISTS daily_basic_hist(
    ts_code TEXT NOT NULL, trade_date TEXT NOT NULL,
    circ_mv REAL, turnover_rate REAL,
    PRIMARY KEY(ts_code, trade_date))""")
con.commit()

have = cur.execute("select max(trade_date) from daily_basic_hist").fetchone()[0]
missing = [r[0] for r in cur.execute(
    "select distinct trade_date from kline_daily where trade_date > coalesce(?, '2000-01-01') "
    "order by trade_date", (have,)).fetchall()]

if not missing:
    print("无新交易日需拉（daily_basic_hist 已覆盖至 %s）" % have)
    con.close()
    sys.exit(0)

print("需补拉 %d 个交易日：%s ~ %s" % (len(missing), missing[0], missing[-1]))
adapter = get_adapter()
t0 = time.time()
done = 0
for d in missing:
    try:
        rows = adapter.daily_basic(d)
    except Exception as e:
        print("  ✗ %s 失败：%s" % (d, str(e)[:80]))
        break
    if not rows:
        continue
    cur.executemany(
        "INSERT OR REPLACE INTO daily_basic_hist(ts_code, trade_date, circ_mv, turnover_rate) "
        "VALUES(:ts_code, :trade_date, :circ_mv, :turnover_rate)",
        [{"ts_code": r["ts_code"], "trade_date": d,
          "circ_mv": (float(r["circ_mv"]) if r.get("circ_mv") not in (None, "") else None),
          "turnover_rate": (float(r["turnover_rate"]) if r.get("turnover_rate") not in (None, "") else None)}
         for r in rows])
    con.commit()
    done += 1
    time.sleep(0.5)

con.close()
print("完成：补拉 %d 个交易日，用时 %.0fs，现覆盖 %s" % (done, time.time() - t0, missing[-1] if done else have))
