# -*- coding: utf-8 -*-
"""文档类交付件承重数字核对（只读）：r381 机械取证 / r1 风险心跳设计。"""
import sqlite3

con = sqlite3.connect("file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro", uri=True)
c = con.cursor()


def one(sql, args=()):
    try:
        return c.execute(sql, args).fetchone()[0]
    except Exception as e:
        return "ERR:" + str(e)[:70]


print("== r381 自报：stock_basic 5567 行 ==")
print("   stock_basic 总行数 =", one("SELECT count(*) FROM stock_basic"))

print("\n== r381 自报：emotion 204 / screener 208 / 仅 screener 4（N/C 新股）==")
tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
cand = [t for t in tabs if any(k in t.lower() for k in ("emotion", "screener", "select", "pick"))]
print("   候选表:", cand)
for t in cand:
    cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
    n = one("SELECT count(*) FROM " + t)
    print("   {:22s} rows={:<7} cols[:8]={}".format(t, n, ",".join(cols[:8])))

if "stock_basic" in tabs:
    cols = [r[1] for r in c.execute("PRAGMA table_info(stock_basic)")]
    print("\n   stock_basic 列表:", ",".join(cols[:14]))

print("\n== r381 自报：注册制 ST 57 只（用 name 含 ST 计数作近似对照）==")
if "stock_basic" in tabs:
    for pat in ("%ST%", "%*ST%"):
        print("   name LIKE {:8s} = {}".format(pat, one("SELECT count(*) FROM stock_basic WHERE name LIKE ?", (pat,))))

print("\n== r1 自报：alert_record 今日 468 条 ==")
print("   alert_record 今日 =", one("SELECT count(*) FROM alert_record WHERE triggered_at >= '2026-09-23'"))
print("   alert_record 总量 =", one("SELECT count(*) FROM alert_record"))
print("   alert_record 最新 =", one("SELECT max(triggered_at) FROM alert_record"))

print("\n== r383 承重断言：两处 ret20 分歧 2396 行（先看有哪些表带 ret20 列）==")
for t in tabs:
    try:
        cols = [r[1] for r in c.execute("PRAGMA table_info({})".format(t))]
    except Exception:
        continue
    if any("ret20" in x or "ret_20" in x for x in cols):
        print("   {:24s} 列: {}".format(t, ",".join(x for x in cols if "ret" in x)))

con.close()
print("\nDONE")
