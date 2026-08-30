"""拉取分钟线数据入库（新浪源，仅最近约 8 个交易日）。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_minute --limit 50      # 前 50 只，5分钟线
    python -m scripts.fetch_minute --freq 1        # 1分钟线
    python -m scripts.fetch_minute --symbol 600519 # 单只股票
"""
import argparse

from app.core.logging import get_logger
from app.services.fetch_service import update_minute_kline

logger = get_logger("fetch_minute", "data")


def parse_args():
    parser = argparse.ArgumentParser(description="拉取分钟线")
    parser.add_argument("--freq", default="5", choices=["1", "5", "15", "30", "60"], help="分钟级别")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 只")
    parser.add_argument("--symbol", default="", help="指定单只 6 位代码")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = update_minute_kline(freq=args.freq, limit=args.limit, symbol=args.symbol)
    logger.info("完成: %s", result)


if __name__ == "__main__":
    main()
