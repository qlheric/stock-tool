"""批量预计算指标落库（indicator_daily）。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_indicators                # 全市场（仅已有K线的股票）
    python -m scripts.fetch_indicators --limit 100    # 前 100 只
    python -m scripts.fetch_indicators --symbol 600519
"""
import argparse

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.services.indicator_service import compute_and_store

logger = get_logger("fetch_indicators", "calc")


def parse_args():
    parser = argparse.ArgumentParser(description="批量计算指标")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 只")
    parser.add_argument("--symbol", default="", help="指定单只 6 位代码")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    db = SessionLocal()
    try:
        if args.symbol:
            stocks = db.query(StockBasic).filter(StockBasic.symbol == args.symbol).all()
        else:
            # 只处理已有K线数据的股票
            codes = (
                db.query(KlineDaily.ts_code)
                .distinct()
                .subquery()
            )
            query = (
                db.query(StockBasic)
                .join(codes, StockBasic.ts_code == codes.c.ts_code)
                .filter(StockBasic.is_active == 1)
            )
            stocks = query.limit(args.limit).all() if args.limit else query.all()
    finally:
        db.close()

    ok = fail = 0
    for stock in stocks:
        try:
            n = compute_and_store(stock.ts_code)
            if n:
                ok += 1
            logger.info("OK %s %s 指标 %d 行", stock.symbol, stock.name, n)
        except Exception as exc:  # noqa: BLE001
            fail += 1
            logger.error("FAIL %s: %s", stock.symbol, exc)
    logger.info("指标计算完成：成功 %d，失败 %d", ok, fail)


if __name__ == "__main__":
    main()
