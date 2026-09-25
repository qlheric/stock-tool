# -*- coding: utf-8 -*-
"""⒜ 无涨跌幅限制缺口的「紧迫度」分析（只读）。

三个问题：
  1) 那 72 行越档样本，**时间上怎么分布**（是否集中在次新股潮）？
  2) 涉事股票**有没有进过我们的选股/影子池**（= 我们是否真的会碰它们）？
  3) 现有链路里**谁在消费** market_rules（= 误判有没有实际出口）？
"""
import os
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.quant import market_rules as mr  # noqa: E402

DB = "file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro"
con = sqlite3.connect(DB, uri=True)
c = con.cursor()

rows = list(c.execute("SELECT ts_code, trade_date, close, pre_close FROM kline_daily "
                      "WHERE pre_close IS NOT NULL AND pre_close > 0"))
by_code = defaultdict(list)
for code, d, close, pre in rows:
    by_code[code].append((d, close, pre))

# 选股排除名单口径（复刻 screener 语义：前缀 ST/*ST/退/N/C）
def excluded(name: str) -> bool:
    return name.startswith(("ST", "*ST", "退", "N", "C"))


names = {r[0]: (r[1] or "") for r in c.execute("SELECT ts_code, name FROM stock_basic")}

viol = []          # (code, date, pct, limit, is_excluded_by_prefix)
n_2_5 = 0
for code, seq in by_code.items():
    seq.sort()
    nm = names.get(code, "")
    for i, (d, close, pre) in enumerate(seq[:5]):
        if i == 0:
            continue
        n_2_5 += 1
        pre_d, dp = Decimal(str(pre)), Decimal(str(close))
        limit = mr.limit_pct(code, is_st=False)
        pct = float((dp - pre_d) / pre_d) * 100
        if abs(pct) > float(limit) * 100 + 0.8:
            viol.append((code, d, round(pct, 2), str(limit), excluded(nm), nm))

print("== 1) 72 行越档样本的时间分布 ==")
by_month = Counter(v[1][:7] for v in viol)
print("  越档行数 = {}（上市后第 2–5 日样本总数 {}）".format(len(viol), n_2_5))
for m in sorted(by_month):
    print("     {}  {:<3d} {}".format(m, by_month[m], "#" * by_month[m]))
print("  按板块：", dict(Counter(v[0].split('.')[-1] for v in viol)))
print("  涉事股票数（去重）= {}".format(len({v[0] for v in viol})))

print("\n== 2) 涉事股票有没有进过我们的池子 ==")
universe_tables = ["morning_pick", "tail_pick", "dragon_pick", "watch_pick", "shadow_pick"]
codes = {v[0] for v in viol}
sym_of = {v[0]: v[5] for v in viol}
for t in universe_tables:
    try:
        hit = [r[0] for r in c.execute("SELECT DISTINCT ts_code FROM {}".format(t))]
    except Exception as e:  # noqa: BLE001
        print("     {:14s} 读取失败 {}".format(t, str(e)[:40]))
        continue
    inter = codes & set(hit)
    print("     {:14s} 总票数={:<5d} 与涉事票交集={}".format(t, len(hit), len(inter)))
    for x in sorted(inter)[:5]:
        print("          {} {}".format(x, sym_of.get(x, "")))

print("\n== 3) 谁在消费 market_rules（误判的实际出口）==")
base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
callers = []
for root, _dirs, files in os.walk(base):
    if any(x in root for x in (".venv", "__pycache__", "tests", "scripts")):
        continue
    for fn in files:
        if not fn.endswith(".py"):
            continue
        fp = os.path.join(root, fn)
        try:
            txt = open(fp, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if re.search(r"market_rules|limit_prices|can_buy_at|can_sell_at", txt):
            for m in re.finditer(r"(?m)^.*(?:market_rules|limit_prices|can_buy_at|can_sell_at).*$", txt):
                callers.append((fp.split("stock-tool")[-1].replace("\\", "/"),
                                m.group(0).strip()[:90]))
seen = set()
for fp, line in callers:
    k = (fp, line)
    if k in seen:
        continue
    seen.add(k)
    print("     {}: {}".format(fp, line))
print("     调用点总数 = {}".format(len(seen)))

print("\n== 结论 ==")
print("  ① 越档集中度：{}".format(
    "集中于 {}".format(max(by_month, key=by_month.get)) if by_month else "无"))
print("  ② 是否进过池子：见上（交集>0 ⇒ 我们真的会碰；=0 ⇒ 当前无实际出口）")
print("  ③ 消费点：见上（若仅 ultimate_strategy_service 的 docstring/import，则引擎未接生产 ⇒ 误判暂无实盘出口）")
con.close()
