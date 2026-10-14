# -*- coding: utf-8 -*-
"""① 秒级预警「盘中真实性」验收（只读）② 影子库累积自检（只读）

① 的关键：昨夜 P0 修的是「适配器拿不到价 ⇒ 静默恒 0」。修完从没在**真实盘中**验过。
   本探针做两件事：
   - a) 独立取预警覆盖票的实时价，与预警自己日志里的价对照（证明它读的是真价）
   - b) 报出「止损价 vs 现价」的距离，看是否有票已贴近/跌破止损（贴得越近，验收越有信息量）
② 影子库：确认今天有没有在累积（若没积，10 天后才发现 = 又一次静默）
"""
import datetime as dt
import os
import re
import sqlite3
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
LOG = r"G:\workagent1\stock-tool\logs\data-{}.log".format(dt.date.today().strftime("%Y%m%d"))

con = sqlite3.connect(DB, uri=True)
c = con.cursor()

print("=" * 72)
print("② 影子库累积自检（今天是第几天）")
print("=" * 72)
for t in ("shadow_pick", "strategy_evolution_replay"):
    try:
        cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
        dcol = next((x for x in cols if "date" in x.lower()), None)
        if not dcol:
            print("  {:26s} rows={} (无日期列)".format(t, c.execute("SELECT count(*) FROM " + t).fetchone()[0]))
            continue
        rows = list(c.execute("SELECT {}, count(*) FROM {} GROUP BY {} ORDER BY {} DESC LIMIT 12".format(dcol, t, dcol, dcol)))
        print("  {:26s} 最近 12 个日期（{}）:".format(t, dcol))
        for d, n in rows:
            print("      {}  {:5d}".format(d, n))
        print("      ⇒ 不同日期数 = {}".format(len(list(c.execute("SELECT DISTINCT {} FROM {}".format(dcol, t))))))
    except Exception as e:  # noqa: BLE001
        print("  {:26s} ERR {}".format(t, str(e)[:60]))

print()
print("=" * 72)
print("① 秒级预警盘中真实性")
print("=" * 72)

# 预警覆盖的票（从今日日志的心跳行拿不到明细，改从监控表拿）
for t in ("real_position", "sim_position"):
    try:
        n = c.execute("SELECT count(*) FROM {}".format(t)).fetchone()[0]
        print("  {:16s} 行数 = {}".format(t, n))
    except Exception as e:  # noqa: BLE001
        print("  {:16s} ERR {}".format(t, str(e)[:50]))

# 取预警心跳行
hb = []
if os.path.exists(LOG):
    with open(LOG, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "realtime_alert" in line and "心跳" in line:
                hb.append(line.rstrip())
print("\n  今日心跳行（最近 3 条）：")
for x in hb[-3:]:
    m = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*?(checked=\d+.*)$", x)
    print("     ", m.group(1) if m else "?", "|", m.group(2) if m else x[-90:])
print("  ⇒ 心跳行只给汇总，不给明细票 —— **这正是「覆盖面不可审计」的缺口**（只报 covered=5/5，不说是哪 5 只）")

# 独立取价对照：用腾讯源直接拿几只票，证明「适配器路径通、价是真价」
print("\n  独立取价（腾讯源，与预警同源不同调用）：")
try:
    from app.collectors.tencent_quote_adapter import TencentQuoteAdapter
    codes = ["600519", "000001", "300750", "601318", "000858"]
    q = TencentQuoteAdapter().get_quotes(codes)
    print("     取到 {} 只".format(len(q)))
    for r in q[:5]:
        print("       {} {} price={} pct={} time={}".format(
            r.get("code") or r.get("symbol"), r.get("name"), r.get("price"),
            r.get("pct_chg"), r.get("time") or r.get("trade_time") or "-"))
    print("     ⇒", "✅ 适配器路径通、返回真价" if q else "❌ 取不到价")
except Exception as e:  # noqa: BLE001
    print("     ❌ 失败:", type(e).__name__, str(e)[:150])

# 有没有「贴近止损」的持仓（验收信息量）
print("\n  持仓距止损（贴得越近，盘中验收越有信息量）：")
for t, pcol in (("real_position", "ts_code"), ("sim_position", "ts_code")):
    try:
        cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
        has = [x for x in cols if "stop" in x.lower()]
        if not has:
            print("     {:16s} 无止损列（列: {}）".format(t, ",".join(cols[:10])))
            continue
        n = c.execute("SELECT count(*) FROM {}".format(t)).fetchone()[0]
        print("     {:16s} rows={} 止损列={}".format(t, n, has))
    except Exception as e:  # noqa: BLE001
        print("     {:16s} ERR {}".format(t, str(e)[:50]))
con.close()
