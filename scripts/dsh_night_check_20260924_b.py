# -*- coding: utf-8 -*-
"""DSH 晚间核查 · 附加核对（只读）2026-09-24 第二轮"""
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

print("--- 1) emotion_daily 最近 6 日（跨日覆盖复查：09-23 行 vs 昨日报告值 51/14/1757/3366/33.6 score23.0）---")
cols = [r[1] for r in q("PRAGMA table_info(emotion_daily)")]
print("   columns:", cols)
for r in q("SELECT * FROM emotion_daily ORDER BY trade_date DESC LIMIT 6"):
    print("   ", r)

print("\n--- 2) tail_pick / dragon_pick / watch_pick / rebound_trigger 今日 ---")
for t in ["tail_pick", "dragon_pick", "watch_pick", "rebound_trigger"]:
    c = q("PRAGMA table_info(%s)" % t)
    datecol = "pick_date"
    names = [x[1] for x in c]
    if "pick_date" not in names:
        datecol = [n for n in names if "date" in n]
        print("   [%s] 无 pick_date，列=%s" % (t, names))
        continue
    print("   [%s] 今日=" % t, q("SELECT COUNT(*) FROM %s WHERE %s='2026-09-24'" % (t, datecol))[0][0])

print("\n--- 3) strategy_skill_weight 组数 + 最近更新时间 ---")
print("   ", q("SELECT COUNT(*) FROM strategy_skill_weight"))
print("   ", q("PRAGMA table_info(strategy_skill_weight)")[:4])

print("\n--- 4) 前向收益口径修复落地证据：forward_return_pct 存在性（不改代码，仅记录）---")
print("   （见 evolution_service.py:708-710 注释与 Π(1+pct_chg/100) 实现）")

print("\n--- 5) kline_daily 今日条数（实时）---")
print("   ", q("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-09-24'")[0][0],
      "| 09-23:", q("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-09-23'")[0][0])

print("\n--- 6) morning_pick 全表 created_at 覆盖 ---")
print("   ", q("SELECT COUNT(*), SUM(CASE WHEN created_at IS NOT NULL THEN 1 ELSE 0 END) FROM morning_pick")[0])

print("\n--- 7) evolution_round 最新 ---")
print("   ", q("SELECT round_no, trade_date, created_at FROM evolution_round ORDER BY round_no DESC LIMIT 2"))

con.close()
