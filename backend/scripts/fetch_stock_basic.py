"""拉取 A 股全量股票基础信息入库。

用法（在 backend/ 目录下）：
    python -m scripts.fetch_stock_basic
数据源优先级：Tushare（若配置 token，含行业/股本）-> AkShare（免费兜底，仅代码+名称）。
"""
from app.collectors.akshare_adapter import AkshareAdapter
from app.collectors.tushare_adapter import TushareAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.ingest import upsert_stock_basic
from app.utils.stock_code import symbol_to_ts_code

logger = get_logger("fetch_stock_basic", "data")


def main() -> None:
    db = SessionLocal()
    try:
        # 优先 Tushare（字段更全），未配置则 AkShare
        tushare = TushareAdapter()
        if tushare.available:
            records = tushare.get_stock_list()
            source = "tushare"
        else:
            records = []
            for r in AkshareAdapter().get_stock_list():
                r["ts_code"] = symbol_to_ts_code(r["symbol"])
                records.append(r)
            source = "akshare"

        created, updated = upsert_stock_basic(db, records)
        logger.info("数据源=%s 完成：新增 %d，更新 %d，总计 %d", source, created, updated, len(records))
    finally:
        db.close()


if __name__ == "__main__":
    main()
