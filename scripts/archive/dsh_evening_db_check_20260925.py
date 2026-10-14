# -*- coding: utf-8 -*-
"""晚间数据核查 · 表状态（只读） —— DSH 2026-09-25

口径：`mode=ro` + `PRAGMA query_only=1`，绝不写入。
用法：cd backend && .\\.venv\\Scripts\\python.exe -X utf8 ..\\scripts\\dsh_evening_db_check_20260925.py [YYYY-MM-DD]
"""
import sqlite3
import sys

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
uri = "file:///" + DB.replace("\\", "/") + "?mode=ro"
con = sqlite3.connect(uri, uri=True, timeout=30)
con.execute("PRAGMA query_only=1")
cur = con.cursor()


def show(title, sql, args=()):
    print("=" * 72)
    print(title)
    try:
        rows = cur.execute(sql, args).fetchall()
        if not rows:
            print("    (无行)")
        for row in rows:
            print("   ", row)
    except Exception as e:  # noqa: BLE001
        print("    ERR:", e)


today = sys.argv[1] if len(sys.argv) > 1 else "2026-09-25"
print("核查日 today =", today)

show("1. evolution_round 最新 5 轮", """
    SELECT round_no, trade_date, created_at FROM evolution_round ORDER BY round_no DESC LIMIT 5""")
show("1b. evolution_round 今日行数", "SELECT COUNT(*) FROM evolution_round WHERE trade_date=?", (today,))

show("2. emotion_daily 最近 5 日 + 今日", """
    SELECT trade_date, COUNT(*) FROM emotion_daily GROUP BY trade_date ORDER BY trade_date DESC LIMIT 5""")

show("3. indicator_daily 最近 5 日", """
    SELECT trade_date, COUNT(*) FROM indicator_daily GROUP BY trade_date ORDER BY trade_date DESC LIMIT 5""")

show("4. kline_daily 最近 8 日（条数 / pct_chg 缺失）", """
    SELECT trade_date, COUNT(*), SUM(CASE WHEN pct_chg IS NULL THEN 1 ELSE 0 END)
    FROM kline_daily WHERE trade_date >= date('now','-14 day') GROUP BY trade_date ORDER BY trade_date DESC""")
show("4b. kline_daily 今日条数", "SELECT COUNT(*) FROM kline_daily WHERE trade_date=?", (today,))

show("5. strategy_evolution 回填计数 + 总额", """
    SELECT COUNT(*) AS 行数, COUNT(pct_1d) AS n1, COUNT(pct_3d) AS n3, COUNT(pct_5d) AS n5 FROM strategy_evolution""")
show("5b. strategy_evolution 最近 8 个选股日", """
    SELECT trade_date, COUNT(*) n, COUNT(pct_1d) n1, COUNT(pct_3d) n3, COUNT(pct_5d) n5
    FROM strategy_evolution GROUP BY trade_date ORDER BY trade_date DESC LIMIT 8""")

show("6. morning_pick created_at 写入链（逐日）", """
    SELECT pick_date, COUNT(*) n, COUNT(created_at) 非空 FROM morning_pick GROUP BY pick_date ORDER BY pick_date DESC LIMIT 10""")
show("6b. morning_pick 列数", "SELECT COUNT(*) FROM pragma_table_info('morning_pick')")

show("7. 各表最大日期总览", """
    SELECT 'kline_daily' t, MAX(trade_date) FROM kline_daily
    UNION ALL SELECT 'emotion_daily', MAX(trade_date) FROM emotion_daily
    UNION ALL SELECT 'indicator_daily', MAX(trade_date) FROM indicator_daily
    UNION ALL SELECT 'strategy_evolution', MAX(trade_date) FROM strategy_evolution
    UNION ALL SELECT 'morning_pick', MAX(pick_date) FROM morning_pick
    UNION ALL SELECT 'tail_pick', MAX(pick_date) FROM tail_pick
    UNION ALL SELECT 'news_flash', MAX(publish_time) FROM news_flash""")

print("=" * 72)
print("DONE（只读）")
con.close()
