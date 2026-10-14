# -*- coding: utf-8 -*-
"""DSH 晚间核查附加项（只读）2026-09-24 —— 09-11 新增核对项对应"""
import sqlite3

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
cur = con.cursor()
cur.execute("PRAGMA query_only=1")

def q(sql, args=()):
    try:
        cur.execute(sql, args)
        return cur.fetchall()
    except Exception as e:
        return [("ERR: %s" % e,)]

print("--- A) morning_pick 表结构（列数 + 是否有 created_at）---")
cols = q("PRAGMA table_info(morning_pick)")
for r in cols:
    print("   ", r)
print("   列数 =", len(cols))
names = [r[1] for r in cols]
print("   created_at 存在 =", "created_at" in names)

print("\n--- A2) morning_pick 最近 8 天 created_at 落值情况 ---")
for r in q("""SELECT pick_date, COUNT(*) n, SUM(CASE WHEN created_at IS NOT NULL AND created_at<>'' THEN 1 ELSE 0 END) has_created_at
              FROM morning_pick GROUP BY pick_date ORDER BY pick_date DESC LIMIT 8"""):
    print("   ", r)

print("\n--- A3) 今日 morning_pick 明细（2026-09-24）---")
for r in q("SELECT * FROM morning_pick WHERE pick_date='2026-09-24' LIMIT 20"):
    print("   ", r)

print("\n--- B) strategy_evolution 回填基数（全表 / 分日期）---")
r = q("""SELECT COUNT(*),
                SUM(CASE WHEN pct_1d IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN pct_3d IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN pct_5d IS NOT NULL THEN 1 ELSE 0 END),
                MAX(trade_date)
         FROM strategy_evolution""")
print("   全表 total/1d/3d/5d/max_date =", r[0])

print("\n   分日期（最近 10 天，回填后应有的值）:")
for r in q("""SELECT trade_date, COUNT(*),
                     SUM(CASE WHEN pct_1d IS NOT NULL THEN 1 ELSE 0 END) d1,
                     SUM(CASE WHEN pct_3d IS NOT NULL THEN 1 ELSE 0 END) d3,
                     SUM(CASE WHEN pct_5d IS NOT NULL THEN 1 ELSE 0 END) d5
              FROM strategy_evolution GROUP BY trade_date ORDER BY trade_date DESC LIMIT 10"""):
    print("   ", r)

print("\n--- B2) 09-11 当日选股行回填数（核对项②原始口径）---")
for r in q("""SELECT trade_date, COUNT(*),
                     SUM(CASE WHEN pct_1d IS NOT NULL THEN 1 ELSE 0 END) d1,
                     SUM(CASE WHEN pct_3d IS NOT NULL THEN 1 ELSE 0 END) d3,
                     SUM(CASE WHEN pct_5d IS NOT NULL THEN 1 ELSE 0 END) d5
              FROM strategy_evolution WHERE trade_date='2026-09-11'"""):
    print("   ", r)

print("\n--- C) evolution_round 最新轮 note / 保护暂停痕迹 ---")
for r in q("SELECT round_no, trade_date, environment, total_records, filled_records, substr(COALESCE(note,''),1,200), created_at FROM evolution_round ORDER BY round_no DESC LIMIT 3"):
    print("   ", r)

print("\n--- D) 今日 emotion_daily 明细 ---")
for r in q("SELECT * FROM emotion_daily WHERE trade_date='2026-09-24'"):
    print("   ", r)

print("\n--- E) 今日 kline_daily 口径抽样（含 pct_chg 缺失数）---")
print("  ", q("""SELECT COUNT(*) n,
                        SUM(CASE WHEN pct_chg IS NULL THEN 1 ELSE 0 END) pct_chg_null,
                        SUM(CASE WHEN close IS NULL OR close=0 THEN 1 ELSE 0 END) close_bad
                 FROM kline_daily WHERE trade_date='2026-09-24'""")[0])
print("   09-23 对照:", q("""SELECT COUNT(*), SUM(CASE WHEN pct_chg IS NULL THEN 1 ELSE 0 END)
                 FROM kline_daily WHERE trade_date='2026-09-23'""")[0])

con.close()
