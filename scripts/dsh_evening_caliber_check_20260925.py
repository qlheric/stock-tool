# -*- coding: utf-8 -*-
"""晚间核查 · 前向收益口径复核（只读） —— DSH 2026-09-25

回答两个问题：
  ① 库里的 pct_1d/3d/5d 是否已按「唯一口径」Π(1+pct_chg) 计算（新口径）；
  ② 还有多少行是旧口径残值（与 Π(1+pct_chg) 差 > 0.3pp）—— 可与修复单自带工具
     `backend/scripts/recalc_forward_return_caliber.py`（默认 dry-run）交叉验证。

口径：`mode=ro` + `PRAGMA query_only=1`。
用法：cd backend && .\\.venv\\Scripts\\python.exe -X utf8 ..\\scripts\\dsh_evening_caliber_check_20260925.py [起始日]
"""
import sqlite3
import sys

DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
uri = "file:///" + DB.replace("\\", "/") + "?mode=ro"
con = sqlite3.connect(uri, uri=True, timeout=60)
con.execute("PRAGMA query_only=1")
c = con.cursor()

since = sys.argv[1] if len(sys.argv) > 1 else "2026-08-01"
days = [r[0] for r in c.execute(
    "SELECT DISTINCT trade_date FROM kline_daily WHERE trade_date>=? ORDER BY trade_date", (since,))]
idx = {d: i for i, d in enumerate(days)}
print("起始日 =", since, "| 交易日数 =", len(days), "|", days[0], "->", days[-1])


def close_on(code, d):
    r = c.execute("SELECT close FROM kline_daily WHERE ts_code=? AND trade_date=?", (code, d)).fetchone()
    return r[0] if r else None


rows = list(c.execute("""SELECT id, trade_date, ts_code, name, strategy_type, pct_1d, pct_3d, pct_5d
                         FROM strategy_evolution
                         WHERE trade_date>=? AND (pct_1d IS NOT NULL OR pct_3d IS NOT NULL OR pct_5d IS NOT NULL)
                         ORDER BY trade_date""", (since,)))

stat = {n: dict(cmp=0, chain=0, maxc=0.0, maxclose=0.0) for n in (1, 3, 5)}
bad_rows = []

for _id, td, code, name, st, p1, p3, p5 in rows:
    i = idx.get(td)
    if i is None:
        continue
    base = close_on(code, td)
    if not base:
        continue
    for n, p in ((1, p1), (3, p3), (5, p5)):
        if p is None or i + n >= len(days):
            continue
        d2 = days[i + n]
        ch = c.execute("""SELECT pct_chg FROM kline_daily
                          WHERE ts_code=? AND trade_date>? AND trade_date<=? ORDER BY trade_date""",
                       (code, td, d2)).fetchall()
        if len(ch) < n or any(x[0] is None for x in ch):
            continue
        cp = 1.0
        for (x,) in ch:
            cp *= 1 + x / 100.0
        chain = round((cp - 1) * 100, 2)
        s = stat[n]
        s['cmp'] += 1
        dc = abs(chain - p)
        s['maxc'] = max(s['maxc'], dc)
        if dc > 0.3:
            s['chain'] += 1
            bad_rows.append((_id, td, d2, code, name, st, n, p, chain, round(dc, 2)))
        tgt = close_on(code, d2)
        if tgt:
            dr = abs(round((tgt / base - 1) * 100, 2) - p)
            s['maxclose'] = max(s['maxclose'], dr)

for n in (1, 3, 5):
    s = stat[n]
    print("%dd: 可比对=%d | 与Π(1+pct_chg)差>0.3pp = %d 行 (最大 %.2fpp) | 与close端点比值差(最大 %.2fpp)"
          % (n, s['cmp'], s['chain'], s['maxc'], s['maxclose']))

print("\n旧口径残值明细（差>0.3pp，行数 %d / 处数 %d）:" % (len({b[0] for b in bad_rows}), len(bad_rows)))
for b in bad_rows:
    print("   id=%s 选股日=%s(+%dd=%s) %s %s %s 存=%.2f%% 新口径=%.2f%% 差=%.2fpp"
          % (b[0], b[1], b[6], b[2], b[3], b[4], b[5], b[7], b[8], b[9]))

print("\nDONE（只读）。对照：backend/scripts/recalc_forward_return_caliber.py --tables strategy_evolution（dry-run 应报同数）")
con.close()
