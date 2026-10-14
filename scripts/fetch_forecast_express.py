# -*- coding: utf-8 -*-
"""业绩披露（forecast 业绩预告 / express 业绩快报）拉取落库 · 无代理包装。

Beta 4.0 step① 补数据。按自然日循环 `forecast(ann_date=)` / `express(ann_date=)`，
一次调用拿某公告日全市场（无需逐股）；point-in-time 用 ann_date，end_date 存报告期。

用法（stock-tool 根目录下，用 backend/.venv 的 python）：
  python scripts/fetch_forecast_express.py                     # 增量：最近 10 自然日
  python scripts/fetch_forecast_express.py --start 20230101    # 回填：2023-01-01 至今
  python scripts/fetch_forecast_express.py --start 20230101 --end 20261014
  python scripts/fetch_forecast_express.py --start 20261001 --force   # 强制重拉（不跳已覆盖）

为什么清代理：见 fetch_financial_factors_noproxy.py —— Tushare 走 Clash 代理会 TLS 挂起。
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import time
from datetime import date, timedelta
from pathlib import Path

# ── 先清代理，再 import 任何网络库 ──
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "api.tushare.pro,localhost,127.0.0.1"
os.environ["no_proxy"] = os.environ["NO_PROXY"]
socket.setdefaulttimeout(20)

ROOT = Path(__file__).resolve().parents[1]   # stock-tool 根目录
sys.path.insert(0, str(ROOT / "backend"))     # app 包在 backend/ 下
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.core.database import SessionLocal  # noqa: E402
from app.models.financial_disclosure import FinancialExpress, FinancialForecast  # noqa: E402
from app.services.financial_disclosure_service import fetch_forecast_express  # noqa: E402


def _counts() -> tuple[int, int]:
    db = SessionLocal()
    try:
        return (
            db.query(FinancialForecast).count(),
            db.query(FinancialExpress).count(),
        )
    finally:
        db.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="拉取 Tushare 业绩预告/快报 落库")
    ap.add_argument("--start", default="", help="起始自然日 YYYYMMDD（缺省=最近 10 天）")
    ap.add_argument("--end", default="", help="结束自然日 YYYYMMDD（缺省=今天）")
    ap.add_argument("--force", action="store_true", help="不跳过已覆盖天（重拉）")
    args = ap.parse_args()

    if not args.start:
        args.start = (date.today() - timedelta(days=10)).strftime("%Y%m%d")
    if not args.end:
        args.end = date.today().strftime("%Y%m%d")

    fc0, ex0 = _counts()
    t0 = time.time()
    result = fetch_forecast_express(args.start, args.end, skip_covered=not args.force)
    fc1, ex1 = _counts()
    print(
        "完成：%s | 预告 %d→%d (+%d) · 快报 %d→%d (+%d) · 用时 %.0fs"
        % (result, fc0, fc1, fc1 - fc0, ex0, ex1, ex1 - ex0, time.time() - t0)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
