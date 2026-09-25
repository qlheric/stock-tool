# -*- coding: utf-8 -*-
"""盘中验收 · 秒级预警取价链路的真实字段（只读，不改任何东西）

问：
  Q1 腾讯适配器 get_quotes 返回的**全部键**与取值（price 到底是哪个键）
  Q2 realtime_alert_service 读的是哪个键做止损比较
  Q3 用一个「必然触发」的输入（把止损抬到天上）验证比较逻辑活着
"""
import os
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

print("=" * 74)
print("Q1 适配器返回的真实键与值")
print("=" * 74)
from app.collectors.tencent_quote_adapter import TencentQuoteAdapter  # noqa: E402

rows = TencentQuoteAdapter().get_quotes(["600519", "000001"])
print("  返回 {} 行".format(len(rows)))
for r in rows[:2]:
    print("  --- {} ---".format(r.get("code") or r.get("symbol")))
    for k in sorted(r.keys()):
        print("     {:22s} = {!r}".format(k, r[k]))

print()
print("=" * 74)
print("Q2 realtime_alert_service 用哪个键做止损比较")
print("=" * 74)
p = os.path.join(BACKEND, "app", "services", "realtime_alert_service.py")
src = open(p, encoding="utf-8", errors="replace").read()
import re  # noqa: E402

for m in re.finditer(r"(?m)^.*(price|qmap|stop|last|close).*$", src):
    ln = m.group(0).strip()
    if any(x in ln for x in ("price", "stop_price", "qmap")):
        print("   ", ln[:130])

print()
print("=" * 74)
print("Q3 必然触发输入：把某持仓止损抬到不可能价，看是否 triggered>0")
print("=" * 74)
import sqlite3  # noqa: E402

con = sqlite3.connect("file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro", uri=True)
for t in ("sim_position", "real_position"):
    try:
        cols = [r[1] for r in con.execute("PRAGMA table_info({})".format(t))]
        rows2 = list(con.execute("SELECT * FROM {} LIMIT 3".format(t)))
        print("  {} 列={}".format(t, ",".join(cols)))
        for r in rows2:
            print("     ", dict(zip(cols, r)))
    except Exception as e:  # noqa: BLE001
        print("  {} ERR {}".format(t, str(e)[:60]))
con.close()
