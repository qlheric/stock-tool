# -*- coding: utf-8 -*-
"""每天盘后模型判断（第五步）：组装当天快照 → 调双模型 → 落库。

用法（stock-tool 根目录，backend/.venv 的 python）：
  python scripts/run_model_judgment.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["no_proxy"] = os.environ["NO_PROXY"]

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.services.daily_model_judgment import run_daily_judgment  # noqa: E402


def main() -> int:
    result = run_daily_judgment()
    print("模型判断完成：%s" % result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
