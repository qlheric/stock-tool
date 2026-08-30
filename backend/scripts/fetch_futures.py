"""股指期货主连数据采集（含基差计算）。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_futures          # 近 30 天
    python -m scripts.fetch_futures --days 90
"""
import argparse

from app.core.logging import get_logger
from app.services.fetch_ext_service import update_futures

logger = get_logger("fetch_futures", "data")


def parse_args():
    parser = argparse.ArgumentParser(description="股指期货数据采集")
    parser.add_argument("--days", type=int, default=30, help="拉取天数")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    n = update_futures(days=args.days)
    logger.info("股指期货采集完成，共 %d 条", n)


if __name__ == "__main__":
    main()
