"""按交易日历补拉日K线缺口。

用法（在 backend/ 目录下）：
    python -m scripts.fix_gaps                # 全市场补缺
    python -m scripts.fix_gaps --limit 100    # 前 100 只
    python -m scripts.fix_gaps --symbol 000007
"""
import argparse

from app.core.logging import get_logger
from app.services.fetch_service import fix_kline_gaps

logger = get_logger("fix_gaps", "data")


def parse_args():
    parser = argparse.ArgumentParser(description="补拉日K线缺口")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 只")
    parser.add_argument("--symbol", default="", help="指定单只 6 位代码")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = fix_kline_gaps(limit=args.limit, symbol=args.symbol)
    logger.info("完成: %s", result)


if __name__ == "__main__":
    main()
