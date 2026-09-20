# -*- coding: utf-8 -*-
"""拉取财务因子并落库（任务13 首批 5 因子）。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_financial_factors --limit 300   # 成交额前 300 只沪深活跃股
参数：
    --limit  N，样本池股票数（成交额前 N，默认 300）
    --start  报告期起始 YYYYMMDD（默认 20230101，覆盖回放区间 3 年）
"""
import argparse

from app.core.logging import get_logger
from app.services.financial_factor_service import fetch_financial_factors

logger = get_logger("fetch_financial_factors", "data")


def parse_args():
    p = argparse.ArgumentParser(description="拉取财务因子")
    p.add_argument("--limit", type=int, default=300, help="样本池股票数（成交额前 N，默认 300）")
    p.add_argument("--full", action="store_true", help="全 A 扩池模式（活跃非 ST 非北交所，覆盖 --limit）")
    p.add_argument("--start", default="20230101", help="报告期起始 YYYYMMDD")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    # 扩池（--full）时 limit=None 走全 A universe；否则维持成交额前 N 的旧行为
    limit = None if args.full else args.limit
    result = fetch_financial_factors(limit=limit, start=args.start)
    logger.info("完成: %s", result)


if __name__ == "__main__":
    main()
