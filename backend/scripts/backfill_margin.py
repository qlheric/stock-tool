"""回补存量财务数据的 gross_margin（东财接口毛利率列为空，改用主营业务利润率）。

用法: python scripts/backfill_margin.py [limit]
覆盖已采股票，更新已有行的 gross_margin。
"""
import sys
import time

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")

from sqlalchemy import select

from app.collectors.enhance_adapter import EnhanceAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.enhance import FinancialMetric
from app.models.stock import StockBasic

logger = get_logger("backfill_margin", "data")


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    db = SessionLocal()
    stocks = db.execute(select(StockBasic).limit(limit)).scalars().all()
    db.close()
    logger.info("回补毛利率：处理 %d 只", len(stocks))

    adapter = EnhanceAdapter()
    updated = 0
    for stock in stocks:
        try:
            records = adapter.get_financial(stock.symbol, stock.ts_code, years=3)
            if not records:
                continue
            db = SessionLocal()
            try:
                for rec in records:
                    if rec.get("gross_margin") is None:
                        continue
                    row = db.execute(
                        select(FinancialMetric).where(
                            FinancialMetric.ts_code == rec["ts_code"],
                            FinancialMetric.report_date == rec["report_date"],
                        )
                    ).scalar_one_or_none()
                    if row is not None and row.gross_margin is None:
                        row.gross_margin = rec["gross_margin"]
                        updated += 1
                db.commit()
            finally:
                db.close()
            time.sleep(0.2)
        except Exception as exc:  # noqa: BLE001
            logger.warning("回补失败 %s: %s", stock.symbol, exc)
    logger.info("回补完成：更新 %d 条毛利率", updated)


if __name__ == "__main__":
    main()
