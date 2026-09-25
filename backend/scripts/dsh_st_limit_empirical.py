# -*- coding: utf-8 -*-
"""ST 涨跌幅档位：用我们自己的行情数据反证「ST=5%」是否还成立（只读）。

判据：若 ST 股实际日涨跌幅出现 |Δ| > 5.5%（超出 5% 档 + 取整余量），
      则「ST 一律 5%」在数据上已被证伪 —— 市场自己给出了反例。
同时按板块分层，验证分层档位（主板 / 创业板·科创板 / 北交所）。
"""
import sqlite3
from collections import defaultdict

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()

# 取 ST/*ST 命名的股票
c.execute("SELECT ts_code, name FROM stock_basic WHERE name LIKE '%ST%'")
st = [(r[0], r[1]) for r in c.fetchall()]
print("stock_basic 中名含 ST 的股票 =", len(st))
bm = {code: name for code, name in st}


def board(code):
    p = code.split(".")[0]
    if p.startswith("688") or p.startswith("689"):
        return "科创板"
    if p.startswith("300") or p.startswith("301"):
        return "创业板"
    if code.endswith(".BJ"):
        return "北交所"
    return "主板"


stat = defaultdict(lambda: {"n": 0, "max": 0.0, "over55": 0, "over105": 0, "over205": 0, "sample": None})
q = ("SELECT ts_code, trade_date, close, pre_close FROM kline_daily "
     "WHERE trade_date >= '2026-08-01' AND pre_close IS NOT NULL AND pre_close > 0")
rows = 0
for code, d, close, pre in c.execute(q):
    if code not in bm:
        continue
    rows += 1
    pct = (close - pre) / pre * 100.0
    b = board(code)
    s = stat[b]
    s["n"] += 1
    if abs(pct) > s["max"]:
        s["max"] = abs(pct)
        s["sample"] = (code, bm[code], d, round(float(pre), 2), round(float(close), 2), round(pct, 2))
    if abs(pct) > 5.5:
        s["over55"] += 1
    if abs(pct) > 10.5:
        s["over105"] += 1
    if abs(pct) > 20.5:
        s["over205"] += 1

print("\n窗口：2026-08-01 起 · kline_daily（ST 股样本行 = %d）\n" % rows)
print("{:<8s} {:>8s} {:>9s} {:>10s} {:>11s} {:>11s}".format(
    "板块", "行数", "最大|Δ|%", ">5.5%行", ">10.5%行", ">20.5%行"))
for b in ("主板", "创业板", "科创板", "北交所"):
    s = stat[b]
    print("{:<8s} {:>8d} {:>9.2f} {:>10d} {:>11d} {:>11d}".format(
        b, s["n"], s["max"], s["over55"], s["over105"], s["over205"]))

print("\n各板块「最大|Δ|」的那一行（自证样本）：")
for b in ("主板", "创业板", "科创板", "北交所"):
    s = stat[b]
    if s["sample"]:
        code, name, d, pre, close, pct = s["sample"]
        print("  {:6s} {} {} pre={} close={} Δ={}%".format(b, code, name, pre, close, pct))

print("\n== 结论判据 ==")
main_over = stat["主板"]["over55"]
gem_over = stat["创业板"]["over55"] + stat["科创板"]["over55"]
print("  主板 ST 出现 >5.5% 的行数 =", main_over, "⇒", "❌『ST=5%』被行情证伪" if main_over else "未证伪（窗口内无越界）")
print("  创业板/科创板 ST 出现 >5.5% 的行数 =", gem_over, "⇒", "❌『ST=5%』被证伪" if gem_over else "未证伪")
print("  若两处都出现 >10.5% 的行，说明真实档位 ≥20%（创业板/科创板）")
con.close()
