# -*- coding: utf-8 -*-
"""一致预期净利润快照拉取落库（akshare 同花顺，逐股 · 无代理）。

Beta 4.0 新工程第二步。一致预期是「当前快照」（历史不可得），逐股拉取成交额前 N。

用法（stock-tool 根目录，backend/.venv 的 python）：
  python scripts/fetch_consensus.py             # 成交额前 800
  python scripts/fetch_consensus.py --limit 300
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
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["no_proxy"] = os.environ["NO_PROXY"]
socket.setdefaulttimeout(20)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from app.core.database import SessionLocal  # noqa: E402
from app.models.consensus_forecast import ConsensusForecast  # noqa: E402
from app.services.consensus_service import fetch_consensus  # noqa: E402


def _count() -> int:
    db = SessionLocal()
    try:
        return db.query(ConsensusForecast).count()
    finally:
        db.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="逐股拉取一致预期净利润快照 落库")
    ap.add_argument("--limit", type=int, default=800, help="样本池大小（成交额前 N，缺省 800）")
    args = ap.parse_args()

    c0 = _count()
    t0 = time.time()
    result = fetch_consensus(limit=args.limit)
    c1 = _count()
    print("完成：%s | 一致预期 %d→%d (+%d) · 用时 %.0fs" % (result, c0, c1, c1 - c0, time.time() - t0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
