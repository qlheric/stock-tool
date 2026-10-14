# -*- coding: utf-8 -*-
"""早盘宝 09:26 空手：根因两问（只读探针）
Q1 现在（09:4x）实时快照能不能拿到？—— 判断 09:26 是「源当时坏了」还是「策略真的没选中」
Q2 今日锁定文件在不在、内容是什么？—— 判断今天是否被「空结果锁定」
"""
import datetime as dt
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

print("== Q2a: _morning_cache_path 实现（锁定文件到底写哪儿）==")
p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "app", "services", "morning_service.py")
txt = open(p, encoding="utf-8", errors="replace").read()
m = re.search(r"def _morning_cache_path\(today: str\):(.*?)\ndef ", txt, re.S)
print(m.group(0)[:500] if m else "  未找到")

print("\n== Q2b: 全盘找可能的锁定/缓存文件 ==")
for pat in ("**/morning*.json", "**/*morning*lock*", "**/cache/**/*morning*"):
    for f in glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), pat),
                       recursive=True):
        try:
            st = os.stat(f)
        except OSError:
            continue
        print("   {}  {}B  {}".format(f.split("stock-tool")[-1], st.st_size,
                                      dt.datetime.fromtimestamp(st.st_mtime).strftime("%m-%d %H:%M")))

print("\n== Q1: 现在实测实时快照（腾讯主源 + 新浪兜底）==")
try:
    from app.collectors.spot_adapter import fetch_spot
    t0 = dt.datetime.now()
    spot = fetch_spot(require_fund=True)
    el = (dt.datetime.now() - t0).total_seconds()
    print("   fetch_spot 返回 {} 条，用时 {:.1f}s".format(len(spot), el))
    if spot:
        print("   样本:", {k: spot[0].get(k) for k in list(spot[0])[:8]})
        withpct = sum(1 for s in spot if s.get("pct_chg") is not None)
        withfund = sum(1 for s in spot if s.get("fund_net") or s.get("main_net") or s.get("net_amount"))
        print("   含 pct_chg 的 = {}；含资金字段的 = {}".format(withpct, withfund))
except Exception as e:  # noqa: BLE001
    print("   ❌ fetch_spot 失败：{}: {}".format(type(e).__name__, str(e)[:200]))
