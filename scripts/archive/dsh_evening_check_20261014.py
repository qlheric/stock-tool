# -*- coding: utf-8 -*-
"""晚间数据核查（只读） 2026-10-14"""
import sqlite3, sys, json

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
TODAY = "2026-10-14"

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
con.row_factory = sqlite3.Row
cur = con.cursor()

def q(sql, args=()):
    cur.execute(sql, args)
    return [dict(r) for r in cur.fetchall()]

out = {}

# 表清单（含 morning_pick 是否含 created_at）
tables = q("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
out["table_count"] = len(tables)
out["morning_pick_has_created_at"] = any("created_at" in (r["sql"] or "") for r in q("SELECT sql FROM sqlite_master WHERE type='table' AND name='morning_pick'"))

# 1. evolution_round 最新
out["evolution_round_latest"] = q("SELECT round_no, trade_date, created_at FROM evolution_round ORDER BY round_no DESC LIMIT 3")

# 2. emotion_daily / indicator_daily 今日
out["emotion_today"] = q("SELECT trade_date, COUNT(*) c FROM emotion_daily WHERE trade_date=? GROUP BY trade_date", (TODAY,))
out["emotion_max_date"] = q("SELECT MAX(trade_date) m, COUNT(*) c FROM emotion_daily")
out["indicator_today"] = q("SELECT trade_date, COUNT(*) c FROM indicator_daily WHERE trade_date=? GROUP BY trade_date", (TODAY,))
out["indicator_max_date"] = q("SELECT MAX(trade_date) m, COUNT(*) c FROM indicator_daily")

# 3. kline_daily 今日条数 + 昨日基准
out["kline_today"] = q("SELECT COUNT(*) c FROM kline_daily WHERE trade_date=?", (TODAY,))
out["kline_max_date"] = q("SELECT MAX(trade_date) m FROM kline_daily")
out["kline_recent"] = q("SELECT trade_date, COUNT(*) c FROM kline_daily WHERE trade_date>=? GROUP BY trade_date ORDER BY trade_date DESC LIMIT 5", ("2026-10-08",))

# 4. morning_pick 今日 + created_at 写入
if out["morning_pick_has_created_at"]:
    out["morning_today"] = q("SELECT pick_date, COUNT(*) c, COUNT(created_at) c_created, MIN(created_at) mn, MAX(created_at) mx FROM morning_pick WHERE pick_date=? GROUP BY pick_date", (TODAY,))
    out["morning_recent"] = q("SELECT pick_date, COUNT(*) c, COUNT(created_at) c_created FROM morning_pick WHERE pick_date>=? GROUP BY pick_date ORDER BY pick_date DESC LIMIT 4", ("2026-10-08",))
else:
    out["morning_today"] = "NO created_at COLUMN"
    out["morning_recent"] = q("SELECT pick_date, COUNT(*) c FROM morning_pick WHERE pick_date>=? GROUP BY pick_date ORDER BY pick_date DESC LIMIT 4", ("2026-10-08",))

# 5. strategy_evolution 回填计数（全表 + 09-11）
out["se_total"] = q("SELECT COUNT(*) c FROM strategy_evolution")
out["se_backfill"] = q("SELECT COUNT(pct_1d) d1, COUNT(pct_3d) d3, COUNT(pct_5d) d5 FROM strategy_evolution")
out["se_0911"] = q("SELECT COUNT(*) c, COUNT(pct_1d) d1, COUNT(pct_3d) d3, COUNT(pct_5d) d5 FROM strategy_evolution WHERE trade_date='2026-09-11'")
out["se_recent_dates"] = q("SELECT trade_date, COUNT(*) c, COUNT(pct_1d) d1, COUNT(pct_3d) d3, COUNT(pct_5d) d5 FROM strategy_evolution WHERE trade_date>=? GROUP BY trade_date ORDER BY trade_date DESC LIMIT 6", ("2026-10-08",))

print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
con.close()
