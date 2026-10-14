"""检查因子回测宇宙是否含北交所 / 是否触发止损（判断 P0-1、P1-3 是否被这段样本覆盖）。

只读，不写数据。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dsh_quant_direction_scan import load_factors  # noqa: E402


def board(ts_code: str) -> str:
    s = (ts_code or "").split(".")[0].zfill(6)
    if s.startswith(("8", "4")):
        return "北交所(8/4)"
    if s.startswith("92"):
        return "北交所(92)"
    if s.startswith("30"):
        return "创业板"
    if s.startswith("68"):
        return "科创板"
    return "主板"


k = load_factors()
codes = sorted(set(k["ts_code"].unique()))
print("宇宙股票数 =", len(codes))
from collections import Counter

c = Counter(board(x) for x in codes)
for b, n in c.most_common():
    print(f"  {b:<14} {n:>5}  ({100.0*n/len(codes):.2f}%)")
print("含北交所 =", any(board(x).startswith("北交所") for x in codes))
print("日期范围 =", k["trade_date"].min(), "..", k["trade_date"].max())
