# -*- coding: utf-8 -*-
"""只读：核对 9-10 相对 9-09 缺失的 6 只票（判断 5547 vs 5553 是否真缺口）。"""
import sqlite3
DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
con = sqlite3.connect("file:" + DB.replace("\\", "/") + "?mode=ro", uri=True, timeout=15)
con.row_factory = sqlite3.Row
cur = con.cursor()

sb_cols = [r[1] for r in cur.execute("PRAGMA table_info(stock_basic)")]
print("stock_basic 列:", sb_cols)
key = "symbol" if "symbol" in sb_cols else "ts_code"

miss = cur.execute(f"""
SELECT k.ts_code FROM kline_daily k
WHERE k.trade_date='2026-09-09'
  AND k.ts_code NOT IN (SELECT ts_code FROM kline_daily WHERE trade_date='2026-09-10')
""").fetchall()
print("\n9-09 有而 9-10 无的票数:", len(miss))
for r in miss:
    code = r["ts_code"]
    info = cur.execute(f"SELECT * FROM stock_basic WHERE {key}=?", (code,)).fetchone()
    print("   ", code, dict(info) if info else "（stock_basic 无记录）")

print("\n近 5 日条数:")
for d in ("2026-09-04", "2026-09-07", "2026-09-08", "2026-09-09", "2026-09-10"):
    n = cur.execute("SELECT COUNT(*) FROM kline_daily WHERE trade_date=?", (d,)).fetchone()[0]
    print("   ", d, n)

print("\n9-10 各交易所前缀分布:", {r[0]: r[1] for r in cur.execute(
    "SELECT substr(ts_code,1,2) AS p, COUNT(*) FROM kline_daily WHERE trade_date='2026-09-10' GROUP BY p ORDER BY 2 DESC")})
con.close()
