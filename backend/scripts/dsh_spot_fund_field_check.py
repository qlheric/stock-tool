# -*- coding: utf-8 -*-
"""核实 spot 快照的资金字段是否真的缺（只读）。
早盘宝文档写「竞价阶段资金字段必需」，若字段缺失 ⇒ 即使代理修好也会 0 入选。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.collectors.spot_adapter import fetch_spot  # noqa: E402

spot = fetch_spot(require_fund=True)
print("fetch_spot 返回 =", len(spot))
if spot:
    s = spot[0]
    print("\n第一条的全部键：")
    print("  ", sorted(s.keys()))
    print("\n字段非空计数（前 200 条样本）：")
    sample = spot[:200]
    keys = sorted(sample[0].keys())
    for k in keys:
        n = sum(1 for x in sample if x.get(k) not in (None, "", 0, 0.0, []))
        print("   {:20s} 非空 {:3d}/200".format(k, n))

# 早盘宝的取舍函数：资金趋势
print("\n早盘宝侧 _fund_trend_ok 与 _score_one 依赖的字段：")
import re
p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "app", "services", "morning_service.py")
txt = open(p, encoding="utf-8", errors="replace").read()
m = re.search(r"def _fund_trend_ok\(r: BidScore\) -> bool:(.*?)\ndef ", txt, re.S)
print(m.group(0)[:700] if m else "  (未找到)")
