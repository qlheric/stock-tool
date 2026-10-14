# -*- coding: utf-8 -*-
"""晚间数据核查（只读·复核版） 2026-10-14 —— 20:35 进化后复核"""
import sqlite3, json

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
TODAY = "2026-10-14"

con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
con.row_factory = sqlite3.Row
cur = con.cursor()

def q(sql, args=()):
    cur.execute(sql, args)
    return [dict(r) for r in cur.fetchall()]

out = {}

# 进化轮次完整行
out["evolution_round_latest"] = q("SELECT * FROM evolution_round ORDER BY round_no DESC LIMIT 2")

# 情绪今日完整行
out["emotion_today"] = q("SELECT * FROM emotion_daily WHERE trade_date=? ORDER BY rowid DESC LIMIT 1", (TODAY,))
out["emotion_max_date"] = q("SELECT MAX(trade_date) m FROM emotion_daily")

# 指标今日 + 基准
out["indicator_today"] = q("SELECT COUNT(*) c FROM indicator_daily WHERE trade_date=?", (TODAY,))
out["indicator_prev"] = q("SELECT trade_date, COUNT(*) c FROM indicator_daily WHERE trade_date>=? GROUP BY trade_date ORDER BY trade_date DESC LIMIT 4", ("2026-10-08",))

# K线今日 + pct_chg 缺失
out["kline_today"] = q("SELECT COUNT(*) c, SUM(CASE WHEN pct_chg IS NULL THEN 1 ELSE 0 END) pct_null FROM kline_daily WHERE trade_date=?", (TODAY,))

# morning_pick 今日
out["morning_today"] = q("SELECT pick_date, COUNT(*) c, COUNT(created_at) c_created, MIN(created_at) mn, MAX(created_at) mx FROM morning_pick WHERE pick_date=? GROUP BY pick_date", (TODAY,))

# tail_pick 今日
out["tail_today"] = q("SELECT pick_date, COUNT(*) c FROM tail_pick WHERE pick_date=? GROUP BY pick_date", (TODAY,))

# strategy_evolution 全表回填 + 今日新记录
out["se_backfill"] = q("SELECT COUNT(*) total, COUNT(pct_1d) d1, COUNT(pct_3d) d3, COUNT(pct_5d) d5 FROM strategy_evolution")
out["se_today"] = q("SELECT trade_date, COUNT(*) c, COUNT(pct_1d) d1, COUNT(pct_3d) d3, COUNT(pct_5d) d5 FROM strategy_evolution WHERE trade_date=? GROUP BY trade_date", (TODAY,))

# 暂停标志 / 锁（文件层，由 pwsh 查，这里查库内 evo 相关派生表最新）
out["master_strategy_latest"] = q("SELECT COUNT(*) c FROM master_strategy")
out["skill_weight_latest"] = q("SELECT COUNT(*) c FROM strategy_skill_weight")

print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
con.close()
