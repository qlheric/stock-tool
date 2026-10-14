# -*- coding: utf-8 -*-
"""每天盘后算必胜候选（新工程攻坚）：先重算业绩验证因子，再算 z-score 组合分排序 top。

用法（stock-tool 根目录，backend/.venv 的 python）：
  python scripts/run_winning_pick.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.services.fundamental_factor_service import compute_fundamental_factors  # noqa: E402
from app.services.winning_pick_service import compute_winning_picks  # noqa: E402


def main() -> int:
    factor_res = compute_fundamental_factors()
    pick_res = compute_winning_picks(top_n=20)
    print(f"因子重算: {factor_res}")
    print(f"必胜候选: {pick_res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
