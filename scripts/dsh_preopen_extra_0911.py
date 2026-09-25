# -*- coding: utf-8 -*-
"""只读补充核验：交易日判定 + 缺失6代码性质 + 昨日选股 + 快讯缺口历史。"""
import sys, os, sqlite3
sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
os.chdir(r"G:\workagent1\stock-tool\backend")

from app.utils.trade_calendar import is_trade_day
for d in ("2026-09-09", "2026-09-10", "2026-09-11", "2026-09-12"):
    print("is_trade_day(%s) = %s" % (d, is_trade_day(d)))

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True, timeout=15)
con.row_factory = sqlite3.Row
cur = con.cursor()

print("\n=== 缺失 6 代码的近期出现日期 ===")
for code in ("301390.SZ", "603159.SH", "000300.SH", "000905.SH", "000016.SH", "000852.SH"):
    rows = [r[0] for r in cur.execute(
        "SELECT trade_date FROM kline_daily WHERE ts_code=? ORDER BY trade_date DESC LIMIT 4", (code,))]
    print("  ", code, rows)

print("\n=== 指数类(000xxx.SH)在库总量与最新日期 ===")
print("  000300.SH 全部日期数:", cur.execute("SELECT COUNT(*) FROM kline_daily WHERE ts_code='000300.SH'").fetchone()[0])
print("  9-10 指数行数:", cur.execute("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-09-10' AND ts_code LIKE '0000%.SH'").fetchone()[0])
print("  9-09 指数行数:", cur.execute("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-09-09' AND ts_code LIKE '0000%.SH'").fetchone()[0])

print("\n=== 快讯今日分布（小时） ===")
for r in cur.execute("SELECT substr(publish_time,12,2) AS h, COUNT(*) FROM news_flash WHERE publish_time>='2026-09-11' GROUP BY h ORDER BY h"):
    print("  ", r[0], "时:", r[1])

print("\n=== 昨日选股 ===")
print("  morning_pick 9-10:", [r[0] for r in cur.execute("SELECT symbol FROM morning_pick WHERE pick_date='2026-09-10' LIMIT 12")])
print("  tail_pick   9-10:", [r[0] for r in cur.execute("SELECT symbol FROM tail_pick WHERE pick_date='2026-09-10' LIMIT 12")])
print("\n=== 昨日情绪 ===")
cols = [r[1] for r in cur.execute("PRAGMA table_info(emotion_daily)")]
print("  列:", cols)
row = cur.execute("SELECT * FROM emotion_daily WHERE trade_date='2026-09-10'").fetchone()
print("  9-10:", dict(row) if row else None)
con.close()
