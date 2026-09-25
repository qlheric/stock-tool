# -*- coding: utf-8 -*-
"""DSH 晚间数据核查（只读，mode=ro + query_only）2026-09-24"""
import sqlite3, sys, os

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"

def q(cur, sql, args=()):
    try:
        cur.execute(sql, args)
        return cur.fetchall()
    except Exception as e:
        return [("ERR: %s" % e,)]

con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
cur = con.cursor()
cur.execute("PRAGMA query_only=1")

print("=== DB: %s ===" % DB)
print("today = 2026-09-24, yesterday = 2026-09-23\n")

print("--- 1) evolution_round 最近 6 轮 ---")
for r in q(cur, "SELECT round_no, trade_date, created_at FROM evolution_round ORDER BY round_no DESC LIMIT 6"):
    print("   ", r)

print("\n--- 1b) evolution_round 表结构 ---")
for r in q(cur, "PRAGMA table_info(evolution_round)"):
    print("   ", r)

print("\n--- 2) 今日/近期各表落库 ---")
for tbl, col in [("kline_daily", "trade_date"), ("emotion_daily", "trade_date"),
                 ("indicator_daily", "trade_date"), ("strategy_evolution", "trade_date"),
                 ("morning_pick", "pick_date"), ("tail_pick", "pick_date"),
                 ("news_flash", None)]:
    if col:
        rows = q(cur, "SELECT %s, COUNT(*) FROM %s WHERE %s >= '2026-09-18' GROUP BY %s ORDER BY %s DESC" % (col, tbl, col, col, col))
    else:
        rows = q(cur, "SELECT substr(publish_time,1,10), COUNT(*) FROM news_flash WHERE publish_time >= '2026-09-18' GROUP BY substr(publish_time,1,10) ORDER BY 1 DESC")
    print("  [%s]" % tbl)
    for r in rows:
        print("      ", r)

print("\n--- 3) kline_daily 最新交易日 TOP6 ---")
for r in q(cur, "SELECT trade_date, COUNT(*) FROM kline_daily GROUP BY trade_date ORDER BY trade_date DESC LIMIT 6"):
    print("   ", r)

print("\n--- 4) 今日 (2026-09-24) 各表计数 ---")
for tbl, col in [("kline_daily", "trade_date"), ("emotion_daily", "trade_date"),
                 ("indicator_daily", "trade_date"), ("strategy_evolution", "trade_date"),
                 ("morning_pick", "pick_date"), ("tail_pick", "pick_date")]:
    r = q(cur, "SELECT COUNT(*) FROM %s WHERE %s = '2026-09-24'" % (tbl, col))
    print("   %-22s %s" % (tbl, r[0][0]))

con.close()
