"""数据质量校验：用 A 股交易日历检查日K线连续性（无缺口）与基本范围。

用法（在 backend/ 目录下）：
    python -m scripts.check_kline_quality --limit 10
"""
import argparse
import datetime as dt

from sqlalchemy import func

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.utils.trade_calendar import get_trade_calendar

logger = get_logger("check_quality", "data")


def parse_args():
    parser = argparse.ArgumentParser(description="校验日K线连续性")
    parser.add_argument("--limit", type=int, default=10, help="抽查的股票数")
    parser.add_argument("--symbol", default="", help="指定单只 6 位代码")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    calendar = get_trade_calendar()
    db = SessionLocal()
    try:
        if args.symbol:
            prefix = "SH" if args.symbol.startswith("6") else "SZ"
            codes = [f"{args.symbol}.{prefix}"]
            rows = (
                db.query(KlineDaily.ts_code)
                .filter(KlineDaily.ts_code.in_(codes))
                .distinct()
                .all()
            )
        else:
            rows = (
                db.query(KlineDaily.ts_code)
                .group_by(KlineDaily.ts_code)
                .having(func.count() > 100)
                .limit(args.limit)
                .all()
            )

        if not rows:
            logger.error("暂无 K 线数据，请先运行 fetch_kline")
            return

        all_ok = True
        for (ts_code,) in rows:
            dates = [
                r[0]
                for r in db.query(KlineDaily.trade_date)
                .filter(KlineDaily.ts_code == ts_code)
                .order_by(KlineDaily.trade_date)
                .all()
            ]
            if len(dates) < 2:
                logger.warning("[WARN] %s 数据过少(%d)", ts_code, len(dates))
                all_ok = False
                continue

            # 用交易日历判断连续性：相邻两条记录之间不应缺少交易日
            gaps = []
            trade_dates_in_range = sorted(d for d in calendar if dates[0] <= d <= dates[-1])
            db_set = set(dates)
            for d in trade_dates_in_range:
                if d not in db_set:
                    gaps.append(d)

            min_close = db.query(func.min(KlineDaily.close)).filter(KlineDaily.ts_code == ts_code).scalar()
            max_close = db.query(func.max(KlineDaily.close)).filter(KlineDaily.ts_code == ts_code).scalar()
            status = "OK" if not gaps else "GAPS"
            if gaps:
                all_ok = False
            logger.info(
                "[%s] %s 共 %d 条 %s ~ %s 价格 %.2f~%.2f 缺%d个交易日%s",
                status, ts_code, len(dates), dates[0], dates[-1], min_close, max_close,
                len(gaps), gaps[:5] if gaps else "",
            )

        logger.info("校验结束: %s", "全部通过" if all_ok else "存在缺口，需补数")
    finally:
        db.close()


if __name__ == "__main__":
    main()
