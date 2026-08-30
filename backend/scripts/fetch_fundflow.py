"""资金数据采集：大单成交 / 行业资金流 / 北向 / 融资融券。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_fundflow                 # 全部资金数据
    python -m scripts.fetch_fundflow --big-deal      # 仅大单
    python -m scripts.fetch_fundflow --industry      # 仅行业资金流
    python -m scripts.fetch_fundflow --north         # 仅北向（汇总+个股前200）
    python -m scripts.fetch_fundflow --margin        # 仅融资融券
"""
import argparse

from app.core.logging import get_logger
from app.services.fetch_ext_service import (
    update_big_deals,
    update_industry_flows,
    update_margin,
    update_north_holds,
    update_north_summary,
)

logger = get_logger("fetch_fundflow", "data")


def parse_args():
    parser = argparse.ArgumentParser(description="资金数据采集")
    parser.add_argument("--big-deal", action="store_true", help="仅大单成交")
    parser.add_argument("--industry", action="store_true", help="仅行业资金流")
    parser.add_argument("--north", action="store_true", help="仅北向")
    parser.add_argument("--margin", action="store_true", help="仅融资融券")
    parser.add_argument("--north-limit", type=int, default=200, help="北向个股数量")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    only = args.big_deal or args.industry or args.north or args.margin

    if args.big_deal or not only:
        logger.info("== 大单成交 ==")
        update_big_deals()
    if args.industry or not only:
        logger.info("== 行业资金流 ==")
        update_industry_flows()
    if args.north or not only:
        logger.info("== 北向资金 ==")
        update_north_summary()
        update_north_holds(limit=args.north_limit)
    if args.margin or not only:
        logger.info("== 融资融券 ==")
        update_margin()


if __name__ == "__main__":
    main()
