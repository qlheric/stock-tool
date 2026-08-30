"""数据库体检 v2：表行数 / 索引 / 统计信息 / 关键查询执行计划（只读）。"""
import sqlite3
import time

con = sqlite3.connect("G:/workagent1/stock-tool/data/stock_tool.db")
cur = con.cursor()

print("sqlite version:", sqlite3.sqlite_version)
print("quick_check:", cur.execute("PRAGMA quick_check").fetchone()[0])

print("\n== 全部表行数（降序前15） ==")
tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
counts = []
for t in tables:
    try:
        counts.append((t, cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]))
    except Exception as e:
        counts.append((t, f"ERR {e}"))
counts.sort(key=lambda x: -(x[1] if isinstance(x[1], int) else 0))
for t, c in counts[:15]:
    print(f"  {t}: {c}")

print("\n== sqlite_stat1 是否存在（ANALYZE 是否跑过） ==")
try:
    print("  rows:", cur.execute("SELECT COUNT(*) FROM sqlite_stat1").fetchone()[0])
except Exception as e:
    print("  不存在:", e)

print("\n== 关键表索引 ==")
for t in ("kline_daily", "indicator_daily", "valuation_daily", "stock_news", "financial_metric",
          "lhb_stock", "lhb_institution", "lhb_seat", "concept_daily", "concept_event",
          "north_flow_daily", "equity_snapshot", "trade_plan", "sim_position", "alert_record"):
    try:
        idx = cur.execute(f"PRAGMA index_list('{t}')").fetchall()
        print(f"  {t}: {[r[1] for r in idx]}")
    except Exception:
        print(f"  {t}: 表不存在")

print("\n== 关键查询执行计划与耗时 ==")
tests = [
    ("最新K线(单股)", "SELECT trade_date, close FROM kline_daily WHERE ts_code='600519.SH' ORDER BY trade_date DESC LIMIT 1"),
    ("连板查询(30行)", "SELECT trade_date, close, pre_close FROM kline_daily WHERE ts_code='600519.SH' AND trade_date<='2026-08-14' ORDER BY trade_date DESC LIMIT 30"),
    ("涨停池扫描(单日)", "SELECT k.ts_code, k.close, k.pre_close, s.name FROM kline_daily k JOIN stock_basic s ON s.ts_code=k.ts_code WHERE k.trade_date='2026-08-14'"),
    ("概念近30天", "SELECT concept_code, trade_date, close FROM concept_daily WHERE trade_date>='2026-07-16' ORDER BY trade_date, id"),
    ("龙虎榜近5日", "SELECT symbol, trade_date, lhb_net FROM lhb_stock WHERE trade_date>='2026-08-10'"),
]
for label, sql in tests:
    cur.execute("EXPLAIN QUERY PLAN " + sql)
    plan = " | ".join((f"{r[0]}{r[2]}{r[3] or ''}"[:60]) for r in cur.fetchall())
    t0 = time.perf_counter()
    cur.execute(sql)
    n = len(cur.fetchall())
    t1 = time.perf_counter()
    print(f"  [{label}] rows={n} exec={t1-t0:.3f}s")
    print(f"     plan: {plan}")
con.close()
print("\ndone")
