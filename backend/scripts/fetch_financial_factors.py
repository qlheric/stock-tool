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
    p.add_argument("--limit", type=int, default=300, help="样本池股票数")
    p.add_argument("--start", default="20230101", help="报告期起始 YYYYMMDD")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    result = fetch_financial_factors(limit=args.limit, start=args.start)
    logger.info("完成: %s", result)


if __name__ == "__main__":
    main()
