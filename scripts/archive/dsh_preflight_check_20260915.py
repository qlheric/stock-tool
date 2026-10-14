# -*- coding: utf-8 -*-
"""盘前巡检只读查询（DSH 2026-09-15）。
只读：sqlite3 mode=ro + PRAGMA query_only=1。不改任何数据。
"""
import sqlite3
import json

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
uri = "file:" + DB.replace("\\", "/") + "?mode=ro"
con = sqlite3.connect(uri, uri=True)
con.execute("PRAGMA query_only=1")
cur = con.cursor()

def one(sql, args=()):
    cur.execute(sql, args)
    return cur.fetchall()

out = {}
out["kline_daily_max"] = one("SELECT MAX(trade_date), COUNT(*) FROM kline_daily WHERE trade_date=(SELECT MAX(trade_date) FROM kline_daily)")
out["emotion_daily_max"] = one("SELECT MAX(trade_date), COUNT(*) FROM emotion_daily WHERE trade_date=(SELECT MAX(trade_date) FROM emotion_daily)")
out["indicator_daily_max"] = one("SELECT MAX(trade_date), COUNT(*) FROM indicator_daily WHERE trade_date=(SELECT MAX(trade_date) FROM indicator_daily)")
out["news_flash_max"] = one("SELECT MAX(publish_time), COUNT(*) FROM news_flash")
out["news_flash_today"] = one("SELECT COUNT(*) FROM news_flash WHERE publish_time LIKE '2026-09-15%'")
out["news_flash_yday"] = one("SELECT COUNT(*) FROM news_flash WHERE publish_time LIKE '2026-09-14%'")

# 昨日交易日 2026-09-14 完整性
out["kline_0914"] = one("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-09-14'")
out["kline_0911"] = one("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-09-11'")
out["kline_0910"] = one("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-09-10'")
out["kline_0914_null_pct"] = one("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-09-14' AND pct_chg IS NULL")
out["kline_recent"] = one("SELECT trade_date, COUNT(*) FROM kline_daily WHERE trade_date>='2026-09-08' GROUP BY trade_date ORDER BY trade_date")

# 选股/落库
for t, col in [("morning_pick", "pick_date"), ("tail_pick", "pick_date"), ("watch_pick", "pick_date"),
               ("dragon_pick", "pick_date"), ("rebound_trigger", "trigger_date"), ("strategy_evolution", "trade_date")]:
    try:
        out["%s_max" % t] = one("SELECT MAX(%s), COUNT(*) FROM %s WHERE %s=(SELECT MAX(%s) FROM %s)" % (col, t, col, col, t))
    except Exception as e:
        out["%s_max" % t] = "ERR: %s" % e

# 待回填（进化数据链）
try:
    out["evolution_pending"] = one("SELECT COUNT(*) FROM strategy_evolution WHERE pct_1d IS NULL OR pct_3d IS NULL OR pct_5d IS NULL")
    out["evolution_total"] = one("SELECT COUNT(*) FROM strategy_evolution")
except Exception as e:
    out["evolution_pending"] = "ERR: %s" % e

con.close()
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
