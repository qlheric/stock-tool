"""国际市场数据采集：美股指数 / 全球指数 / 外汇。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_market           # 近 30 天
    python -m scripts.fetch_market --days 90
"""
import argparse

from app.core.logging import get_logger
from app.services.fetch_ext_service import update_market

logger = get_logger("fetch_market", "data")


def parse_args():
    parser = argparse.ArgumentParser(description="国际市场数据采集")
    parser.add_argument("--days", type=int, default=30, help="拉取天数")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    n = update_market(days=args.days)
    logger.info("国际市场采集完成，共 %d 条", n)


if __name__ == "__main__":
    main()
