# -*- coding: utf-8 -*-
"""核查 C 指纹变化是「数据增长」还是「规则被改」（只读）。

判据：非 ST 行数增加的同时，**逐日新增行都落在新的交易日** ⇒ 数据增长；
      若同一交易日的行数变多 ⇒ 可能是补数据或改了口径，需另查。
"""
import sqlite3
from collections import Counter

con = sqlite3.connect("file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro", uri=True)
c = con.cursor()
st = {r[0] for r in c.execute("SELECT ts_code FROM stock_basic WHERE name LIKE '%ST%'")}
rows = list(c.execute(
    "SELECT ts_code, trade_date FROM kline_daily "
    "WHERE pre_close IS NOT NULL AND pre_close > 0 AND trade_date >= '2026-08-01'"))
nst = Counter(d for code, d in rows if code not in st)
stc = Counter(d for code, d in rows if code in st)

print("非 ST 行合计 =", sum(nst.values()), " ST 行合计 =", sum(stc.values()))
print("\n最近 8 个交易日的非 ST 行数：")
for d in sorted(nst)[-8:]:
    print("   {}  {:5d}".format(d, nst[d]))
print("\n最近 8 个交易日的 ST 行数：")
for d in sorted(stc)[-8:]:
    print("   {}  {:5d}".format(d, stc[d]))
print("\n交易日总数 =", len(nst))
print("⇒ 若最新交易日行数明显少于前一日 ⇒ 该日数据仍在陆续入库（数据增长解释成立）")
con.close()
