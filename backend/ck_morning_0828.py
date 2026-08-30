# -*- coding: utf-8 -*-
"""8-28 晨间项目状态检查。"""
import sys
sys.stdout.reconfigure(encoding='utf-8')
import datetime as dt
from app.core.database import SessionLocal
from sqlalchemy import text
db = SessionLocal()
print(f"[{dt.datetime.now():%H:%M:%S}] 晨间状态 ==")

print("\n=== 1. 昨日(8-27)数据完整 ===")
for d in ['2026-08-26','2026-08-27']:
    c = db.execute(text("SELECT COUNT(*) FROM kline_daily WHERE trade_date=:d"), {'d':d}).scalar()
    print(f"  {d} K线: {c}")
for r in db.execute(text("SELECT round_no, trade_date FROM evolution_round ORDER BY round_no DESC LIMIT 2")).fetchall():
    print(f"  evolution_round: {r[0]} {r[1]}")

print("\n=== 2. 进化权重(关键) ===")
for r in db.execute(text("SELECT environment, strategy_type, status, weight FROM evolution_skill WHERE strategy_type IN ('morning','tail')")).fetchall():
    print(f"  {r[0]} {r[1]}: {r[2]} w={r[3]}")

print("\n=== 3. 概念板块补全进度 ===")
for d in ['2026-08-27','2026-08-28']:
    cov = db.execute(text("SELECT COUNT(DISTINCT concept_code) FROM concept_member WHERE trade_date=:d"), {'d':d}).scalar()
    print(f"  {d}: {cov}/504")

print("\n=== 4. 今日待跑任务(09:15/09:20/09:26) ===")
print("  09:15 到期提醒(D1-D6 今日到期!)")
print("  09:20 进化核验")
print("  09:26 早盘宝(带 auction_signal/trend)")
db.close()
