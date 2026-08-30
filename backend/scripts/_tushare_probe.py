# -*- coding: utf-8 -*-
"""Tushare 权限实测（120 免费积分档）：逐个接口试调，确认可用范围。"""
import sys

import tushare as ts

TOKEN = "61fd8d1553a45b7e8df638ac501a19fadbed80cda02a608b96b05aad"
ts.set_token(TOKEN)
pro = ts.pro_api()

tests = [
    ("trade_cal（交易日历）", lambda: pro.trade_cal(exchange="SSE", start_date="20260801", end_date="20260831")),
    ("stock_basic（股票列表）", lambda: pro.stock_basic(exchange="", list_status="L", fields="ts_code,symbol,name,list_date")),
    ("daily（日线）", lambda: pro.daily(ts_code="600519.SH", start_date="20260801", end_date="20260829")),
    ("daily_basic（每日指标）", lambda: pro.daily_basic(ts_code="600519.SH", start_date="20260801", end_date="20260829")),
    ("fina_indicator（财务指标）", lambda: pro.fina_indicator(ts_code="600519.SH", start_date="20250101", end_date="20251231")),
    ("income（利润表）", lambda: pro.income(ts_code="600519.SH", start_date="20250101", end_date="20251231")),
]

for name, fn in tests:
    try:
        df = fn()
        n = 0 if df is None else len(df)
        print(f"✅ {name}: 可用，返回 {n} 行")
    except Exception as e:
        msg = str(e)[:80]
        print(f"❌ {name}: {msg}")
