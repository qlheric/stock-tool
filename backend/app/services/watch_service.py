"""自选股服务：CRUD + 盯盘列表数据。"""
import datetime as dt

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.models.watch import WatchItem
from app.services.stock_service import resolve_ts_code

logger = get_logger("watch_service", "data")


def add_watch(ts_code: str, group_name: str = "默认", note: str = "") -> dict:
    db = SessionLocal()
    try:
        stock = db.query(StockBasic).filter(StockBasic.ts_code == ts_code).first()
        if stock is None:
            return {"error": f"股票 {ts_code} 不存在"}
        exists = (
            db.query(WatchItem)
            .filter(WatchItem.ts_code == ts_code, WatchItem.group_name == group_name)
            .first()
        )
        if exists:
            return {"error": "已在自选股中"}
        item = WatchItem(
            ts_code=ts_code,
            symbol=stock.symbol,
            group_name=group_name,
            note=note,
            created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        return {"id": item.id}
    finally:
        db.close()


def remove_watch(item_id: int) -> bool:
    db = SessionLocal()
    try:
        item = db.get(WatchItem, item_id)
        if item is None:
            return False
        db.delete(item)
        db.commit()
        return True
    finally:
        db.close()


def list_watch() -> list[dict]:
    """自选股列表（含实时价格/涨跌，腾讯 qt 轻量批量报价，一次 HTTP 几十 ms）。"""
    db = SessionLocal()
    try:
        items = db.query(WatchItem).order_by(WatchItem.sort_order, WatchItem.id).all()
    finally:
        db.close()

    if not items:
        return []

    # 轻量实时报价（腾讯 qt，指数+个股同构，自选数量少 → 一次 HTTP；失败降级 None）
    spot: dict[str, dict] = {}
    try:
        from app.collectors.tencent_quote_adapter import TencentQuoteAdapter

        quotes = TencentQuoteAdapter().get_quotes([it.symbol for it in items])
        spot = {q["symbol"]: q for q in quotes}
    except Exception:  # noqa: BLE001
        spot = {}

    db = SessionLocal()
    try:
        names = {item.ts_code: _stock_name(db, item.ts_code) for item in items}
    finally:
        db.close()

    result = []
    for item in items:
        s = spot.get(item.symbol)
        result.append(
            {
                "id": item.id,
                "ts_code": item.ts_code,
                "symbol": item.symbol,
                "group_name": item.group_name,
                "note": item.note,
                "close": s.get("close") if s else None,
                "pct_chg": s.get("pct_chg") if s else None,
                "trade_date": dt.date.today().isoformat(),
                "name": names.get(item.ts_code, ""),
            }
        )
    return result


def _stock_name(db, ts_code: str) -> str:
    stock = db.query(StockBasic).filter(StockBasic.ts_code == ts_code).first()
    return stock.name if stock else ""
