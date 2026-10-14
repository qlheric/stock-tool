# -*- coding: utf-8 -*-
"""财务报表（balancesheet 合同负债/预付款 + cashflow CapEx/OCF）逐股拉取落库 · 无代理。

Beta 4.0 新工程第二步。逐股拉取（Tushare 不支持 period 全市场批量，需 ts_code），
全 A 约 5000 股 × 2 接口、0.5s 节流 ≈ 40 分钟。

用法（stock-tool 根目录，backend/.venv 的 python）：
  python scripts/fetch_financial_statements.py              # 全 A 扩池
  python scripts/fetch_financial_statements.py --limit 300  # 成交额前 300（快速抽样）

为什么清代理：见 fetch_financial_factors_noproxy.py —— Tushare 走 Clash 代理会 TLS 挂起。
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import time
from pathlib import Path

for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "api.tushare.pro,localhost,127.0.0.1"
os.environ["no_proxy"] = os.environ["NO_PROXY"]
socket.setdefaulttimeout(20)

ROOT = Path(__file__).resolve().parents[1]   # stock-tool 根目录
sys.path.insert(0, str(ROOT / "backend"))     # app 包在 backend/ 下
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.core.database import SessionLocal  # noqa: E402
from app.models.financial_statement import FinancialBalanceSheet, FinancialCashFlow  # noqa: E402
from app.services.financial_statement_service import fetch_financial_statements  # noqa: E402


def _counts() -> tuple[int, int]:
    db = SessionLocal()
    try:
        return (
            db.query(FinancialBalanceSheet).count(),
            db.query(FinancialCashFlow).count(),
        )
    finally:
        db.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="逐股拉取 Tushare 资产负债表/现金流量表 落库")
    ap.add_argument("--limit", type=int, default=None, help="样本池大小（缺省=全 A）")
    ap.add_argument("--start", default="20230101")
    ap.add_argument("--end", default="")
    args = ap.parse_args()

    b0, c0 = _counts()
    t0 = time.time()
    result = fetch_financial_statements(limit=args.limit, start=args.start, end=args.end)
    b1, c1 = _counts()
    print(
        "完成：%s | 资产负债表 %d→%d (+%d) · 现金流量表 %d→%d (+%d) · 用时 %.0fs"
        % (result, b0, b1, b1 - b0, c0, c1, c1 - c0, time.time() - t0)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
