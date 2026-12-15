# -*- coding: utf-8 -*-
"""9-08 手动补跑进化核心链（DSH 判断数据充分；跳过全市场完整性保护与参数进化）。
步骤：record/backfill/refine（run_evolution）→ 中枢（run_evolution_round）。
每步 flush 输出进度。
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

print(f"start {time.strftime('%H:%M:%S')}", flush=True)

from app.services.evolution_service import run_evolution

print(f"run_evolution begin {time.strftime('%H:%M:%S')}", flush=True)
try:
    r1 = run_evolution()
    print(f"run_evolution OK {time.strftime('%H:%M:%S')}: {r1}", flush=True)
except Exception as e:  # noqa: BLE001
    print(f"run_evolution FAILED {time.strftime('%H:%M:%S')}: {e}", flush=True)

from app.services.master_strategy_service import run_evolution_round

print(f"run_evolution_round begin {time.strftime('%H:%M:%S')}", flush=True)
try:
    r2 = run_evolution_round()
    print(f"run_evolution_round OK {time.strftime('%H:%M:%S')}: {r2}", flush=True)
except Exception as e:  # noqa: BLE001
    print(f"run_evolution_round FAILED {time.strftime('%H:%M:%S')}: {e}", flush=True)

print(f"DONE {time.strftime('%H:%M:%S')}", flush=True)
