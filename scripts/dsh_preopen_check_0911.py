# -*- coding: utf-8 -*-
"""盘前巡检只读查询（2026-09-11 DSH）：以 sqlite3 只读模式（URI mode=ro）打开库，不做任何写入。"""
import sqlite3, os, json, sys

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
uri = "file:" + DB.replace("\\", "/") + "?mode=ro"
con = sqlite3.connect(uri, uri=True, timeout=15)
con.row_factory = sqlite3.Row
cur = con.cursor()

def q(sql, args=()):
    try:
        return [dict(r) for r in cur.execute(sql, args).fetchall()]
    except Exception as e:
        return [{"error": str(e)}]

out = {}
out["db_path"] = DB
out["db_bytes"] = os.path.getsize(DB)
out["readonly_mode"] = "uri mode=ro"

# 交易日历：最近 10 个交易日 & 2026-09-10 / 2026-09-11 是否交易日
tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")}
out["has_trade_calendar"] = "trade_calendar" in tables
if "trade_calendar" in tables:
    cols = [r[1] for r in cur.execute("PRAGMA table_info(trade_calendar)")]
    out["trade_calendar_cols"] = cols
    datecol = "trade_date" if "trade_date" in cols else ("cal_date" if "cal_date" in cols else cols[1])
    flagcol = "is_open" if "is_open" in cols else None
    out["trade_calendar_recent"] = q(
        f"SELECT * FROM trade_calendar WHERE {datecol} <= '2026-09-11' ORDER BY {datecol} DESC LIMIT 8")
    out["is_open_0910"] = q(f"SELECT * FROM trade_calendar WHERE {datecol}='2026-09-10'")
    out["is_open_0911"] = q(f"SELECT * FROM trade_calendar WHERE {datecol}='2026-09-11'")

def maxdate(tbl, col):
    d = q(f"SELECT MAX({col}) AS mx, COUNT(*) AS n FROM {tbl}")
    return d[0] if d else {}

for tbl, col in [("kline_daily", "trade_date"), ("emotion_daily", "trade_date"), ("indicator_daily", "trade_date")]:
    if tbl in tables:
        m = maxdate(tbl, col)
        rows = q(f"SELECT {col} AS d, COUNT(*) AS n FROM {tbl} GROUP BY {col} ORDER BY {col} DESC LIMIT 6")
        out[tbl] = {"max": m, "recent_days": rows}
        # 昨日条数
        out[tbl]["count_0910"] = q(f"SELECT COUNT(*) AS n FROM {tbl} WHERE {col}='2026-09-10'")
        out[tbl]["count_0909"] = q(f"SELECT COUNT(*) AS n FROM {tbl} WHERE {col}='2026-09-09'")
    else:
        out[tbl] = "MISSING TABLE"

if "news_flash" in tables:
    out["news_flash"] = {
        "max": q("SELECT MAX(publish_time) AS mx, COUNT(*) AS n FROM news_flash"),
        "today_count": q("SELECT COUNT(*) AS n FROM news_flash WHERE publish_time >= '2026-09-11'"),
        "recent": q("SELECT publish_time, substr(title,1,40) AS t FROM news_flash ORDER BY publish_time DESC LIMIT 5"),
    }

# 选股记录（早盘宝/尾盘宝）
for tbl, col in [("morning_pick", "pick_date"), ("tail_pick", "pick_date")]:
    if tbl in tables:
        out[tbl] = {"max": maxdate(tbl, col),
                    "count_0910": q(f"SELECT COUNT(*) AS n FROM {tbl} WHERE {col}='2026-09-10'")}

# strategy_evolution 最新
if "strategy_evolution" in tables:
    out["strategy_evolution"] = {
        "max": maxdate("strategy_evolution", "trade_date"),
        "count_0910": q("SELECT COUNT(*) AS n FROM strategy_evolution WHERE trade_date='2026-09-10'"),
        "null_backfill_0910": q("SELECT SUM(CASE WHEN pct_1d IS NULL THEN 1 ELSE 0 END) AS null1d, COUNT(*) AS n FROM strategy_evolution WHERE trade_date='2026-09-10'"),
    }

# 库内全部表清单
out["tables"] = sorted(tables)
con.close()
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
