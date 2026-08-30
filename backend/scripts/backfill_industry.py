# -*- coding: utf-8 -*-
"""行业补齐多轮执行：每轮处理当前缺口，轮间冷却 90s，最多 5 轮。"""
import sys
import time

sys.stdout.reconfigure(errors="replace")
from app.services.board_service import backfill_board_em

total_filled = 0
for round_no in range(1, 6):
    print(f"=== 第 {round_no} 轮 ===")
    r = backfill_board_em()
    filled = r.get("filled", 0)
    total_filled += filled
    failed = r.get("failed", [])
    print(f"本轮补齐 {filled}/{r.get('total', 0)}，累计 {total_filled}，剩余缺口 {len(failed)}")
    if not failed:
        print("✅ 缺口清零")
        break
    if round_no < 5:
        print("冷却 90s 后继续…")
        time.sleep(90)
print(f"完成：累计补齐 {total_filled}")
