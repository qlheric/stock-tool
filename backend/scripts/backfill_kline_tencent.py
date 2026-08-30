"""腾讯前复权日K 应急回补脚本（mootdx 替代方案，HTTP 不封 IP）。

用法：
    python scripts/backfill_kline_tencent.py 600519 000001      # 指定股票
    python scripts/backfill_kline_tencent.py --watch            # 自选 + 模拟持仓股票
    python scripts/backfill_kline_tencent.py --watch 600519     # 自选持仓 + 指定
"""
import sys

from app.collectors.tencent_kline_adapter import TencentKlineAdapter
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.ingest import upsert_kline_daily

logger = get_logger("backfill_kline_tencent", "data")


def _watch_symbols() -> list[str]:
    from app.models.sim import SimPosition
    from app.models.watch import WatchItem

    db = SessionLocal()
    try:
        syms = {w.symbol for w in db.query(WatchItem).all()}
        syms |= {p.symbol for p in db.query(SimPosition).all()}
        return sorted(syms)
    finally:
        db.close()


def main(argv: list[str]) -> int:
    symbols: list[str] = []
    if "--watch" in argv:
        symbols += _watch_symbols()
    symbols += [a for a in argv if a.isdigit() and len(a) == 6]
    symbols = list(dict.fromkeys(symbols))  # 去重保序
    if not symbols:
        print(__doc__)
        return 1

    adapter = TencentKlineAdapter()
    db = SessionLocal()
    total = 0
    try:
        for sym in symbols:
            try:
                records = adapter.get_daily_kline(sym)
                if not records:
                    print(f"[EMPTY] {sym}")
                    continue
                # ts_code 需匹配库内格式（600519.SH），查 stock_basic
                from app.models.stock import StockBasic
                stock = db.query(StockBasic).filter(StockBasic.symbol == sym).first()
                ts_code = stock.ts_code if stock else f"{sym}.SH"
                n = upsert_kline_daily(db, ts_code, records)
                total += n
                print(f"[OK] {sym} {'+%d' % n if n else '已是最新'} ({records[0]['trade_date']}~{records[-1]['trade_date']})")
            except Exception as exc:  # noqa: BLE001
                print(f"[FAIL] {sym}: {exc}")
        print(f"完成：{len(symbols)} 只，新增 {total} 行")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
