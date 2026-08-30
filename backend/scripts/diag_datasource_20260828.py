# -*- coding: utf-8 -*-
"""诊断: 新浪指数实时接口耗时/成败 + morning_screen 今日落库 + 日志写入情况"""
import sys, time, datetime as dt

print("== 1. akshare 新浪指数实时 ==")
import akshare as ak
t0 = time.time()
try:
    df = ak.stock_zh_index_spot_sina()
    print(f"OK 耗时 {time.time()-t0:.1f}s rows={len(df)}")
    print(df.head(3).to_string())
except Exception as e:
    print(f"FAIL 耗时 {time.time()-t0:.1f}s {type(e).__name__}: {e}")

print()
print("== 2. morning_pick 今日记录 ==")
from app.core.database import SessionLocal
from app.models.morning_pick import MorningPick
db = SessionLocal()
try:
    today = dt.date.today().isoformat()
    rows = db.query(MorningPick).filter(MorningPick.pick_date == today).all()
    print(f"trade_date={today} morning_pick 条数={len(rows)}")
    from app.models.evolution import StrategyEvolution
    ev = db.query(StrategyEvolution).filter(StrategyEvolution.trade_date == today).count()
    print(f"strategy_evolution 今日条数={ev}")
except Exception as e:
    print(f"DB FAIL: {type(e).__name__}: {e}")
finally:
    db.close()

print()
print("== 3. 日志文件今日写入情况 ==")
import os, glob
for p in sorted(glob.glob(os.path.join("logs", "*20260828*"))):
    st = os.stat(p)
    print(f"{os.path.basename(p)} size={st.st_size} mtime={dt.datetime.fromtimestamp(st.st_mtime)}")
