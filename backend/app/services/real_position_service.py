"""真实持仓服务：手动录入买入/卖出流水 → 加权成本持仓 + 实时盈亏。

- buy：买入（首次建仓或加仓，加权平均成本）
- sell：卖出（部分或全部，自动算盈亏；剩余归零则持仓 closed）
- list_positions：实时价（腾讯 qt 轻量批量，与主页 2s 滚动同源）+ 浮盈/市值
- 全部 try/except 容错，单仓异常不影响其他
"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.real_position import RealPosition, RealTrade
from app.models.stock import StockBasic
from app.services.stock_service import resolve_ts_code

logger = get_logger("real_position", "data")


def _now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def buy(ts_code: str, price: float, qty: int, trade_date: str = "", stop_price: float | None = None, note: str = "") -> dict:
    """买入（建仓/加仓）。price 为成交价，qty 为股数。返回持仓信息。"""
    if not ts_code or price is None or price <= 0 or qty is None or qty <= 0:
        return {"error": "代码/价格/数量不合法"}
    resolved = resolve_ts_code(ts_code)
    if resolved is None:
        return {"error": f"未找到股票 {ts_code}"}
    ts_code = resolved
    trade_date = trade_date or dt.date.today().isoformat()

    db = SessionLocal()
    try:
        stock = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
        name = stock.name if stock else ts_code.split(".")[0]
        symbol = stock.symbol if stock else ts_code.split(".")[0]
        pos = (
            db.query(RealPosition)
            .filter(RealPosition.ts_code == ts_code, RealPosition.status == "open")
            .first()
        )
        if pos:
            # 加仓：加权平均成本
            total_cost = pos.avg_cost * pos.qty + price * qty
            pos.qty += qty
            pos.avg_cost = round(total_cost / pos.qty, 4)
            pos.updated_at = _now()
            if stop_price is not None:
                pos.stop_price = stop_price
            if note:
                pos.note = (pos.note + "；" + note)[:200]
        else:
            pos = RealPosition(
                ts_code=ts_code, symbol=symbol, name=name,
                qty=qty, avg_cost=round(price, 4),
                stop_price=stop_price, note=note,
                status="open", updated_at=_now(),
            )
            db.add(pos)
        db.add(
            RealTrade(
                ts_code=ts_code, symbol=symbol, name=name, action="buy",
                price=price, qty=qty, amount=round(price * qty, 2),
                trade_date=trade_date, reason=note, created_at=_now(),
            )
        )
        db.commit()
        db.refresh(pos)
        logger.info("真实买入 %s %s %d股 @%.2f 持仓成本%.4f", symbol, name, qty, price, pos.avg_cost)
        return {"id": pos.id, "symbol": symbol, "name": name, "qty": pos.qty, "avg_cost": pos.avg_cost}
    finally:
        db.close()


def sell(ts_code: str, price: float, qty: int, trade_date: str = "", reason: str = "") -> dict:
    """卖出（部分或全部）。自动算盈亏，剩余归零则持仓 closed。"""
    if not ts_code or price is None or price <= 0 or qty is None or qty <= 0:
        return {"error": "代码/价格/数量不合法"}
    resolved = resolve_ts_code(ts_code)
    if resolved is None:
        return {"error": f"未找到股票 {ts_code}"}
    ts_code = resolved
    trade_date = trade_date or dt.date.today().isoformat()

    db = SessionLocal()
    try:
        pos = (
            db.query(RealPosition)
            .filter(RealPosition.ts_code == ts_code, RealPosition.status == "open")
            .first()
        )
        if pos is None:
            return {"error": f"{ts_code} 无持仓可卖"}
        if qty > pos.qty:
            return {"error": f"卖出数量 {qty} 超过持仓 {pos.qty}"}

        # 卖出盈亏（按加权成本）
        pnl = round((price - pos.avg_cost) * qty, 2)
        pnl_pct = round((price - pos.avg_cost) / pos.avg_cost * 100, 2) if pos.avg_cost else None

        db.add(
            RealTrade(
                ts_code=ts_code, symbol=pos.symbol, name=pos.name, action="sell",
                price=price, qty=qty, amount=round(price * qty, 2),
                pnl=pnl, pnl_pct=pnl_pct,
                trade_date=trade_date, reason=reason, created_at=_now(),
            )
        )
        if qty == pos.qty:
            pos.status = "closed"
            pos.qty = 0
            pos.closed_at = _now()
            pos.updated_at = _now()
            result = {"closed": True}
        else:
            pos.qty -= qty
            pos.updated_at = _now()
            result = {"closed": False}
        db.commit()
        logger.info("真实卖出 %s %d股 @%.2f 盈亏%+.2f", pos.symbol, qty, price, pnl)
        return {**result, "symbol": pos.symbol, "name": pos.name, "pnl": pnl, "pnl_pct": pnl_pct, "remain_qty": pos.qty}
    finally:
        db.close()


def list_positions() -> list[dict]:
    """当前持仓（open）+ 实时价/浮盈/市值（腾讯 qt 轻量批量）。"""
    db = SessionLocal()
    try:
        positions = (
            db.query(RealPosition)
            .filter(RealPosition.status == "open")
            .order_by(RealPosition.updated_at.desc())
            .all()
        )
    finally:
        db.close()
    if not positions:
        return []

    # 实时价（腾讯 qt，一次 HTTP；失败则现价 None，浮盈按成本计 0）
    quotes: dict[str, dict] = {}
    try:
        from app.collectors.tencent_quote_adapter import TencentQuoteAdapter

        quotes = {q["symbol"]: q for q in TencentQuoteAdapter().get_quotes([p.symbol for p in positions])}
    except Exception as exc:  # noqa: BLE001
        logger.warning("真实持仓实时价失败: %s", exc)

    result = []
    for p in positions:
        q = quotes.get(p.symbol, {})
        close = q.get("close")
        cost_total = p.avg_cost * p.qty
        mv = close * p.qty if close else None
        float_pnl = (close - p.avg_cost) * p.qty if close else None
        float_pnl_pct = (close - p.avg_cost) / p.avg_cost * 100 if close and p.avg_cost else None
        result.append(
            {
                "id": p.id,
                "ts_code": p.ts_code,
                "symbol": p.symbol,
                "name": p.name,
                "qty": p.qty,
                "avg_cost": p.avg_cost,
                "cost_total": round(cost_total, 2),
                "close": close,
                "pct_chg": q.get("pct_chg"),
                "mv": round(mv, 2) if mv is not None else None,
                "float_pnl": round(float_pnl, 2) if float_pnl is not None else None,
                "float_pnl_pct": round(float_pnl_pct, 2) if float_pnl_pct is not None else None,
                "stop_price": p.stop_price,
                "note": p.note or "",
                "updated_at": p.updated_at or "",
            }
        )
    return result


def list_trades(limit: int = 50) -> list[dict]:
    """买卖流水（新→旧）。"""
    db = SessionLocal()
    try:
        rows = (
            db.query(RealTrade)
            .order_by(RealTrade.trade_date.desc(), RealTrade.id.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": t.id,
                "symbol": t.symbol,
                "name": t.name,
                "action": t.action,
                "price": t.price,
                "qty": t.qty,
                "amount": t.amount,
                "pnl": t.pnl,
                "pnl_pct": t.pnl_pct,
                "trade_date": t.trade_date,
                "reason": t.reason or "",
            }
            for t in rows
        ]
    finally:
        db.close()


def set_stop(position_id: int, stop_price: float | None) -> dict:
    """设置/取消止损价。"""
    db = SessionLocal()
    try:
        pos = db.get(RealPosition, position_id)
        if pos is None or pos.status != "open":
            return {"error": "持仓不存在"}
        pos.stop_price = stop_price
        pos.updated_at = _now()
        db.commit()
        return {"id": pos.id, "stop_price": stop_price}
    finally:
        db.close()


def delete_position(position_id: int) -> dict:
    """删除持仓记录（连同流水不删，保留审计）。"""
    db = SessionLocal()
    try:
        pos = db.get(RealPosition, position_id)
        if pos is None:
            return {"error": "持仓不存在"}
        db.delete(pos)
        db.commit()
        return {"deleted": True}
    finally:
        db.close()


def has_open_positions() -> bool:
    """是否存在真实持仓（盘中持仓信号推送开关用）。"""
    db = SessionLocal()
    try:
        return db.query(RealPosition.id).filter(RealPosition.status == "open").first() is not None
    finally:
        db.close()
