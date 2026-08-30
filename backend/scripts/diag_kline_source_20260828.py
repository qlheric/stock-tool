# -*- coding: utf-8 -*-
"""测试腾讯 qfqday 是否有今日(8-28) bar + 当前锁/计数状态"""
import datetime as dt
import sqlite3

# 1. 腾讯 qfqday 抽 3 只新浪未出今日数据的股票测试
from app.collectors.akshare_adapter import AkshareAdapter

_adapter = AkshareAdapter()
samples = ["600519", "000001", "300750"]
for code in samples:
    try:
        rows = _adapter._get_kline_daily_tx(code, "20260820", "20260828")
        if rows:
            last = rows[-1]
            print(f"TX {code}: last={last.get('trade_date')} close={last.get('close')} n={len(rows)}")
        else:
            print(f"TX {code}: 空")
    except Exception as e:
        print(f"TX {code}: FAIL {type(e).__name__}: {e}")

# 2. 新浪 stock_zh_a_daily 同 3 只对比
import akshare as ak

for code in samples:
    try:
        df = ak.stock_zh_a_daily(symbol=code, start_date="20260820", end_date="20260828", adjust="qfq")
        last = df.iloc[-1]
        print(f"SINA {code}: last={last['date']} close={last['close']} n={len(df)}")
    except Exception as e:
        print(f"SINA {code}: FAIL {type(e).__name__}: {e}")

# 3. 当前锁与计数
import os

lock = r"G:\workagent1\stock-tool\logs\kline_fetch.lock"
print("lock exists:", os.path.exists(lock), "mtime:", dt.datetime.fromtimestamp(os.path.getmtime(lock)) if os.path.exists(lock) else "-")
conn = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
n = conn.execute("SELECT COUNT(*) FROM kline_daily WHERE trade_date='2026-08-28'").fetchone()[0]
print("8-28 bars:", n)
conn.close()
