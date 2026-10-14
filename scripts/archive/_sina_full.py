# -*- coding: utf-8 -*-
"""新浪 49 行业全量重采：验证缺口 146 是否能被新浪覆盖。"""
import sys
import time

sys.stdout.reconfigure(errors="replace")
import akshare as ak

spot = ak.stock_sector_spot(indicator="新浪行业")
boards = {}
t0 = time.time()
ok = fail = 0
for _, row in spot.iterrows():
    board_name = str(row.get("板块", "")).strip()
    sector_label = str(row.get("label", "")).strip()
    try:
        detail = ak.stock_sector_detail(sector=sector_label)
        for _, d in detail.iterrows():
            code = str(d.get("code", "")).strip().zfill(6)
            boards[code] = board_name
        ok += 1
    except Exception as e:  # noqa: BLE001
        fail += 1
        print(f"  FAIL {board_name}: {type(e).__name__} {str(e)[:60]}")
    time.sleep(0.3)
print(f"行业 {ok} 成功 / {fail} 失败, 成分 {len(boards)} 只, 耗时 {(time.time()-t0):.0f}s")

import sqlite3

con = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
cur = con.cursor()
missing = [
    r[0]
    for r in cur.execute(
        "SELECT symbol FROM stock_basic WHERE is_active=1 AND symbol NOT IN (SELECT symbol FROM stock_board)"
    ).fetchall()
]
print(f"缺口 {len(missing)} 只，新浪能覆盖其中:")
covered_by_sina = [m for m in missing if m in boards]
print(f"  {len(covered_by_sina)} 只（样例 {covered_by_sina[:5]}）")
print("仍缺:", len(missing) - len(covered_by_sina), "只")
con.close()
