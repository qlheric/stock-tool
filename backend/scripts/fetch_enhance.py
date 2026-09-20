"""增强数据采集：新闻 / 财务 / 估值。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_enhance --news --limit 50            # 新闻（初始增量）
    python -m scripts.fetch_enhance --news --news-refresh        # 新闻（刷新已采 + 清理过期）
    python -m scripts.fetch_enhance --financial --limit 50       # 财务
    python -m scripts.fetch_enhance --valuation                   # 估值（Tushare 全市场，增量）
    python -m scripts.fetch_enhance --all --limit 50             # 全部

估值（2026-09-16 换形态）：已改为 Tushare `daily_basic` 全市场、按**交易日**推进，
与 `--limit`（股票数）无关；回填区间用 `--start/--end`：
    python -m scripts.fetch_enhance --valuation --start 2026-08-15 --end 2026-09-16
"""
import argparse

from app.core.logging import get_logger
from app.services.fetch_enhance_service import (
    update_financial,
    update_news,
    update_valuation,
)

logger = get_logger("fetch_enhance", "data")


def parse_args():
    parser = argparse.ArgumentParser(description="增强数据采集")
    parser.add_argument("--news", action="store_true", help="新闻")
    parser.add_argument("--news-refresh", action="store_true", help="新闻刷新模式（更新已采+清理过期）")
    parser.add_argument("--financial", action="store_true", help="财务")
    parser.add_argument("--valuation", action="store_true", help="估值（Tushare 全市场）")
    parser.add_argument("--start", default=None, help="估值回填起始日 YYYY-MM-DD（自动钳到口径断点）")
    parser.add_argument("--end", default=None, help="估值回填结束日 YYYY-MM-DD（默认今天）")
    parser.add_argument("--all", action="store_true", help="全部")
    parser.add_argument("--refresh", action="store_true", help="刷新模式（更新已采股票的最新数据）")
    parser.add_argument("--limit", type=int, default=50, help="股票数量")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    refresh = args.refresh or args.news_refresh
    if args.all or args.news:
        logger.info("== 新闻采集（%s） ==", "刷新" if refresh else "增量")
        update_news(limit=args.limit, refresh=refresh)
    if args.all or args.financial:
        logger.info("== 财务采集（%s） ==", "刷新" if refresh else "增量")
        update_financial(limit=args.limit, refresh=refresh)
    if args.all or args.valuation:
        logger.info("== 估值采集（Tushare 全市场 · %s） ==", "刷新" if refresh else "增量")
        update_valuation(limit=args.limit, refresh=refresh, start=args.start, end=args.end)


if __name__ == "__main__":
    main()
