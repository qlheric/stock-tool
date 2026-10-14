# -*- coding: utf-8 -*-
"""手动触发盘后日K增量 + 胜率回填，验证样本产生。"""
import sys

sys.stdout.reconfigure(errors="replace")
from app.collectors.jobs import job_posttrade

print("触发盘后日K增量…")
job_posttrade()
print("盘后任务完成，检查 K 线…")

import sqlite3

con = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
cur = con.cursor()
d = cur.execute("SELECT MAX(trade_date) FROM kline_daily").fetchone()[0]
print("K线最新日期:", d)

if d >= "2026-08-17":
    from app.services.morning_service import _backfill_morning
    from app.services.tail_service import _backfill_results

    _backfill_morning()
    _backfill_results()
    f1 = cur.execute("SELECT COUNT(*) FROM morning_pick WHERE pct_1d IS NOT NULL").fetchone()[0]
    t1 = cur.execute("SELECT COUNT(*) FROM tail_pick WHERE pct_1d IS NOT NULL").fetchone()[0]
    f3 = cur.execute("SELECT COUNT(*) FROM morning_pick WHERE pct_3d IS NOT NULL").fetchone()[0]
    print(f"回填后: 早盘宝 1日 {f1} 条 / 3日 {f3} 条, 尾盘宝 1日 {t1} 条")
con.close()
