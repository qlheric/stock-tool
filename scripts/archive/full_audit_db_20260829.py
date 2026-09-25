# -*- coding: utf-8 -*-
"""2026-08-29 全项目深度体检：数据库层（表结构/核心表数据/进化状态/两级架构/数据新鲜度）。"""
import json
import sqlite3
import datetime as dt
from collections import defaultdict

db = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db", timeout=300)
cur = db.cursor()

print("=" * 60)
print("1) 数据库完整性")
print("=" * 60)
cur.execute("PRAGMA quick_check")
print("quick_check:", cur.fetchone()[0])
cur.execute("PRAGMA journal_mode")
print("journal_mode:", cur.fetchone()[0])
cur.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'")
print("表总数:", cur.fetchone()[0])

print()
print("=" * 60)
print("2) 核心表行数")
print("=" * 60)
KEY_TABLES = [
    "stock_basic", "stock_board", "kline_daily", "indicator_daily", "minute_kline",
    "strategy_evolution", "master_strategy", "strategy_skill_weight", "evolution_round",
    "evolution_skill", "strategy_parameter", "morning_pick", "tail_pick", "watch_pick",
    "dragon_pick", "rebound_trigger", "concept_board", "concept_member", "emotion_daily",
    "financial_metric", "valuation_daily", "news_flash", "alert_rule", "trade_calendar",
]
for t in KEY_TABLES:
    try:
        n = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"  {t:<24} {n}")
    except Exception as e:
        print(f"  {t:<24} 错误: {e}")

print()
print("=" * 60)
print("3) 数据新鲜度（最近交易日数据）")
print("=" * 60)
for t, col in [("kline_daily", "trade_date"), ("indicator_daily", "trade_date"), ("minute_kline", "trade_date")]:
    try:
        row = cur.execute(f"SELECT MAX({col}) FROM {t}").fetchone()
        print(f"  {t} 最新日期: {row[0]}")
    except Exception as e:
        print(f"  {t} 错误: {e}")
print("  kline_daily 最近5个交易日条数:")
try:
    for r in cur.execute("SELECT trade_date, COUNT(*) FROM kline_daily GROUP BY trade_date ORDER BY trade_date DESC LIMIT 5"):
        print(f"    {r[0]}: {r[1]}")
except Exception as e:
    print("  错误:", e)
for t, col in [("morning_pick", "pick_date"), ("tail_pick", "pick_date"), ("emotion_daily", "trade_date")]:
    try:
        row = cur.execute(f"SELECT MAX({col}) FROM {t}").fetchone()
        print(f"  {t} 最新日期: {row[0]}")
    except Exception as e:
        print(f"  {t} 错误: {e}")
try:
    row = cur.execute("SELECT COUNT(*) FROM tail_pick WHERE factors IS NOT NULL AND factors != '{}'").fetchone()
    print(f"  tail_pick 带 factors 的行: {row[0]}")
except Exception as e:
    print("  tail_pick factors 检查错误:", e)

print()
print("=" * 60)
print("4) 进化策略数据")
print("=" * 60)
print("  strategy_evolution 总量/已回填(pct_3d):")
for r in cur.execute("SELECT COUNT(*), SUM(CASE WHEN pct_3d IS NOT NULL THEN 1 ELSE 0 END) FROM strategy_evolution"):
    print(f"    总 {r[0]}，已回填 {r[1]}")
print("  按策略分布（总数/已回填）:")
for r in cur.execute(
    "SELECT strategy_type, COUNT(*), SUM(CASE WHEN pct_3d IS NOT NULL THEN 1 ELSE 0 END) "
    "FROM strategy_evolution GROUP BY strategy_type ORDER BY 2 DESC"
):
    print(f"    {r[0]:<26} {r[1]:>4} / {r[2] or 0}")
print("  进化轮次（最近5轮）:")
for r in cur.execute("SELECT round_no, trade_date, filled_records, substr(note,1,60) FROM evolution_round ORDER BY round_no DESC LIMIT 5"):
    print(f"    round{r[0]} {r[1]} filled={r[2]}  {r[3]}")
print("  master_strategy 按状态:")
for r in cur.execute("SELECT status, COUNT(*) FROM master_strategy GROUP BY status"):
    print(f"    {r[0]}: {r[1]}")
print("    L1 板块级(board!=全部):", cur.execute("SELECT COUNT(*) FROM master_strategy WHERE board!='全部'").fetchone()[0])
print("    morning_dim/tail_dim 行:", cur.execute("SELECT COUNT(*) FROM master_strategy WHERE board LIKE 'morning_dim:%' OR board LIKE 'tail_dim:%'").fetchone()[0])
print("  strategy_skill_weight 按状态:")
for r in cur.execute("SELECT status, COUNT(*) FROM strategy_skill_weight GROUP BY status"):
    print(f"    {r[0]}: {r[1]}")
print("    维度行 morning_dim/tail_dim:")
for r in cur.execute("SELECT strategy_type, COUNT(*) FROM strategy_skill_weight WHERE strategy_type LIKE 'morning_dim:%' OR strategy_type LIKE 'tail_dim:%' GROUP BY 1 ORDER BY 1"):
    print(f"      {r[0]}: {r[1]}")
print("    板块级行(board!=全部) 按策略:")
for r in cur.execute("SELECT strategy_type, COUNT(*) FROM strategy_skill_weight WHERE board!='全部' GROUP BY 1 ORDER BY 2 DESC LIMIT 10"):
    print(f"      {r[0]}: {r[1]}")
print("  evolution_skill 按状态:")
for r in cur.execute("SELECT status, COUNT(*) FROM evolution_skill GROUP BY status"):
    print(f"    {r[0]}: {r[1]}")
print("  strategy_parameter 行:")
for r in cur.execute("SELECT environment, board, strategy_type, sample_count FROM strategy_parameter ORDER BY strategy_type LIMIT 12"):
    print(f"    {r[0]}/{r[1]}/{r[2]} 样本{r[3]}")

print()
print("=" * 60)
print("5) 两级架构（板块粒度）")
print("=" * 60)
print("  StockBoard 覆盖: 行业数", cur.execute("SELECT COUNT(DISTINCT board) FROM stock_board").fetchone()[0],
      "，个股数", cur.execute("SELECT COUNT(DISTINCT symbol) FROM stock_board").fetchone()[0])
print("  concept_board:", cur.execute("SELECT COUNT(*) FROM concept_board").fetchone()[0],
      "，concept_member:", cur.execute("SELECT COUNT(*) FROM concept_member").fetchone()[0])
print("  概念板块覆盖(成员映射的板块数):", cur.execute("SELECT COUNT(DISTINCT concept_code) FROM concept_member").fetchone()[0])
print("  板块×策略回填样本分布（≥3 的组）:")
bd = defaultdict(int)
boards = {r[0]: r[1] for r in cur.execute("SELECT symbol, board FROM stock_board")}
for stype, factors, ts_code in cur.execute(
    "SELECT strategy_type, factors, ts_code FROM strategy_evolution WHERE pct_3d IS NOT NULL"
):
    if stype == "industry":
        try:
            b = json.loads(factors or "{}").get("industry", "全部")
        except Exception:
            b = "全部"
    elif stype in ("morning", "tail"):
        continue
    else:
        b = boards.get((ts_code or "").split(".")[0], "全部")
    bd[(stype, b)] += 1
ge3 = sorted(((k, v) for k, v in bd.items() if v >= 3), key=lambda x: -x[1])
print(f"    共 {len(bd)} 组，≥3 样本 {len(ge3)} 组；最大组样本: {ge3[0][1] if ge3 else 0}")
for k, v in ge3[:8]:
    print(f"      {k[0]} / {k[1]}: {v}")

print()
print("=" * 60)
print("6) 环境与达标进度")
print("=" * 60)
try:
    from collections import Counter
    envs = Counter(r[0] for r in cur.execute("SELECT environment FROM strategy_evolution"))
    print("  记录环境分布:", dict(envs))
except Exception as e:
    print("  环境分布错误:", e)
rows = cur.execute("SELECT pct_3d FROM strategy_evolution WHERE pct_3d IS NOT NULL").fetchall()
if rows:
    n = len(rows)
    wins = sum(1 for r in rows if (r[0] or 0) > 0)
    print(f"  整体3日胜率: {round(wins/n*100,1)}% (n={n})，达标线 55%")
db.close()
print()
print("体检脚本完成")
