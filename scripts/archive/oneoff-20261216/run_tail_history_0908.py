# -*- coding: utf-8 -*-
"""9-08 尾盘宝盘后补生成（run_tail_screen_history）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.services.tail_service import run_tail_screen_history  # noqa: E402

result = run_tail_screen_history("2026-09-08")
print("TAIL RESULT:", result)
