"""A组 SQLite 快速优化：建索引 → 清理超期估值 → ANALYZE。"""
import sqlite3
import time

DB = "G:/workagent1/stock-tool/data/stock_tool.db"
con = sqlite3.connect(DB)
cur = con.cursor()
cur.execute("PRAGMA busy_timeout=10000")

def run(label, sql):
    t0 = time.perf_counter()
    try:
        cur.execute(sql)
        con.commit()
        print(f"[OK] {label}: {time.perf_counter()-t0:.2f}s", flush=True)
    except Exception as e:
        print(f"[FAIL] {label}: {e}", flush=True)

# 1) 涨停池扫描所需索引（情绪引擎/连板梯队全表扫 → 索引扫描）
run("index kline_daily(trade_date)", "CREATE INDEX IF NOT EXISTS ix_kline_daily_trade_date ON kline_daily(trade_date)")
# 2) 估值清理需要按日期删（否则全表扫 11.7M 行）
run("index valuation_daily(trade_date)", "CREATE INDEX IF NOT EXISTS ix_valuation_daily_trade_date ON valuation_daily(trade_date)")

# 3) 估值近2年保留策略核查（清理任务每日03:00自动执行，此处只报告）
import datetime as dt
cutoff = (dt.date.today() - dt.timedelta(days=730)).isoformat()
total = cur.execute("SELECT COUNT(*) FROM valuation_daily").fetchone()[0]
old = cur.execute("SELECT COUNT(*) FROM valuation_daily WHERE trade_date < ?", (cutoff,)).fetchone()[0]
print(f"估值表: 总 {total} 行, 超期(2年前) {old} 行, cutoff={cutoff}", flush=True)
if old > 0:
    # SQLite 不支持 DELETE..LIMIT，用子查询分批删
    deleted = 0
    while True:
        cur.execute(
            "DELETE FROM valuation_daily WHERE id IN "
            "(SELECT id FROM valuation_daily WHERE trade_date < ? LIMIT 200000)",
            (cutoff,),
        )
        n = cur.rowcount
        con.commit()
        deleted += n
        print(f"  已删 {deleted}/{old}", flush=True)
        if n < 200000:
            break
    print(f"清理完成: 删除 {deleted} 行", flush=True)

# 4) ANALYZE（更新统计信息，查询计划器优化）
t0 = time.perf_counter()
cur.execute("PRAGMA optimize")
con.commit()
print(f"PRAGMA optimize: {time.perf_counter()-t0:.2f}s", flush=True)
t0 = time.perf_counter()
cur.execute("ANALYZE")
con.commit()
print(f"ANALYZE: {time.perf_counter()-t0:.2f}s", flush=True)
print("sqlite_stat1 rows:", cur.execute("SELECT COUNT(*) FROM sqlite_stat1").fetchone()[0], flush=True)
con.close()
print("done")
