# -*- coding: utf-8 -*-
"""valuation_daily 逐日覆盖曲线（找"完整覆盖"截至日）——DSH 派单 20260911-0100 前置。

只读生产库。pb/pe_ttm 尾部疑似只补 100 只/日（分片轮转），必须定位可用截止日。
"""
import sqlite3
import sys

sys.stdout.reconfigure(encoding='utf-8')

DB_RO = 'file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro'
con = sqlite3.connect(DB_RO, uri=True)
cur = con.cursor()

print('=== pb 逐日覆盖：找 <3000 只的交易日（尾部/头部缺口）===')
rows = cur.execute(
    "select trade_date, count(distinct ts_code) c from valuation_daily "
    "where indicator='pb' group by trade_date order by trade_date").fetchall()
thin = [r for r in rows if r[1] < 3000]
print('  总交易日 %d，其中 <3000 只的 %d 日' % (len(rows), len(thin)))
if thin:
    print('  薄日明细：')
    for d, c in thin:
        print('    %s  %d 只' % (d, c))

full = [r for r in rows if r[1] >= 3000]
if full:
    print('\n  完整覆盖区间：%s ~ %s（%d 日，均值 %.0f 只）' % (
        full[0][0], full[-1][0], len(full), sum(r[1] for r in full) / len(full)))

print('\n=== 月末截面日（每月最后交易日）的 valuation 覆盖 ===')
last = {}
for d, c in rows:
    last[d[:7]] = (d, c)
for ym in sorted(last):
    d, c = last[ym]
    print('  %s  月末交易日 %s  %5d 只  %s' % (ym, d, c, '✅' if c >= 3000 else '❌ 薄'))

con.close()
print('\n探针4 done。')
