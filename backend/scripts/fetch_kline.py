"""拉取日K线数据入库。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_kline                 # 全市场（近3年）
    python -m scripts.fetch_kline --limit 50      # 仅前 50 只（快速验证）
    python -m scripts.fetch_kline --symbol 600519 # 单只股票
    python -m scripts.fetch_kline --incremental 5 # 只拉最近 5 天（盘后增量）
参数：
    --start        开始日期 YYYY-MM-DD，默认 3 年前
    --limit        N，只处理前 N 只
    --symbol       指定单只 6 位代码
    --incremental  N，只拉最近 N 个自然日（与 --start 互斥）
"""
import argparse

from app.core.logging import get_logger
from app.services.fetch_service import update_daily_kline

logger = get_logger("fetch_kline", "data")


def parse_args():
    parser = argparse.ArgumentParser(description="拉取日K线")
    parser.add_argument("--start", default="", help="开始日期 YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 只")
    parser.add_argument("--symbol", default="", help="指定单只 6 位代码")
    parser.add_argument("--incremental", type=int, default=0, help="只拉最近 N 个自然日")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = update_daily_kline(
        start=args.start,
        limit=args.limit,
        symbol=args.symbol,
        incremental_days=args.incremental,
    )
    logger.info("完成: %s", result)


if __name__ == "__main__":
    main()
