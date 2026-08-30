"""模拟盘服务：手动/信号开仓、止损监控、组合统计。"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.models.sim import SimPosition, SimTrade
from app.models.stock import StockBasic
from app.services.stock_service import resolve_ts_code

logger = get_logger("sim_service", "data")

DEFAULT_QTY = 100  # 每次买入 100 股
STOP_LOSS = 0.08  # 默认止损 8%


def open_position(ts_code: str, strategy: str = "manual", stop_loss: float = STOP_LOSS) -> dict:
    """按最新收盘价开仓（模拟买入）。"""
    db = SessionLocal()
    try:
        stock = db.execute(select(StockBasic).where(StockBasic.ts_code == ts_code)).scalar_one_or_none()
        if stock is None:
            return {"error": f"股票 {ts_code} 不存在"}
        # 已有持仓则不开新仓
        existing = (
            db.query(SimPosition)
            .filter(SimPosition.ts_code == ts_code, SimPosition.status == "open")
            .first()
        )
        if existing:
            return {"error": "该股票已有持仓"}
        k = (
            db.query(KlineDaily)
            .filter(KlineDaily.ts_code == ts_code)
            .order_by(KlineDaily.trade_date.desc())
            .first()
        )
        if k is None or k.close is None:
            return {"error": "无行情数据"}
        today = k.trade_date
        pos = SimPosition(
            ts_code=ts_code,
            symbol=stock.symbol,
            name=stock.name,
            strategy=strategy,
            buy_date=today,
            buy_price=k.close,
            qty=DEFAULT_QTY,
            status="open",
            stop_price=round(k.close * (1 - stop_loss), 2),
        )
        db.add(pos)
        db.add(
            SimTrade(
                ts_code=ts_code, symbol=stock.symbol, name=stock.name, strategy=strategy,
                action="buy", price=k.close, qty=DEFAULT_QTY, trade_date=today, reason="开仓",
            )
        )
        db.commit()
        db.refresh(pos)
        logger.info("模拟开仓 %s %s @ %.2f", stock.symbol, stock.name, k.close)
        return {"id": pos.id, "price": k.close}
    finally:
        db.close()


def close_position(position_id: int, reason: str = "手动平仓") -> dict:
    """平仓（按最新收盘价）。"""
    db = SessionLocal()
    try:
        pos = db.get(SimPosition, position_id)
        if pos is None or pos.status != "open":
            return {"error": "持仓不存在或已平仓"}
        k = (
            db.query(KlineDaily)
            .filter(KlineDaily.ts_code == pos.ts_code)
            .order_by(KlineDaily.trade_date.desc())
            .first()
        )
        if k is None or k.close is None:
            return {"error": "无行情数据"}
        sell_price = k.close
        pnl_pct = (sell_price - pos.buy_price) / pos.buy_price * 100
        pos.status = "closed"
        pos.sell_date = k.trade_date
        pos.sell_price = sell_price
        pos.pnl_pct = round(pnl_pct, 2)
        db.add(
            SimTrade(
                ts_code=pos.ts_code, symbol=pos.symbol, name=pos.name, strategy=pos.strategy,
                action="sell", price=sell_price, qty=pos.qty, trade_date=k.trade_date, reason=reason,
            )
        )
        db.commit()
        logger.info("模拟平仓 %s %s @ %.2f (%.1f%%)", pos.symbol, pos.name, sell_price, pnl_pct)
        return {"id": pos.id, "price": sell_price, "pnl_pct": pnl_pct}
    finally:
        db.close()


def check_stop_loss() -> dict:
    """检查持仓是否触发止损，触发则自动平仓。"""
    db = SessionLocal()
    try:
        positions = db.query(SimPosition).filter(SimPosition.status == "open").all()
        closed = 0
        for pos in positions:
            k = (
                db.query(KlineDaily)
                .filter(KlineDaily.ts_code == pos.ts_code)
                .order_by(KlineDaily.trade_date.desc())
                .first()
            )
            if k and pos.stop_price and k.close <= pos.stop_price:
                sell_price = k.close
                pnl_pct = (sell_price - pos.buy_price) / pos.buy_price * 100
                pos.status = "closed"
                pos.sell_date = k.trade_date
                pos.sell_price = sell_price
                pos.pnl_pct = round(pnl_pct, 2)
                db.add(
                    SimTrade(
                        ts_code=pos.ts_code, symbol=pos.symbol, name=pos.name, strategy=pos.strategy,
                        action="sell", price=sell_price, qty=pos.qty, trade_date=k.trade_date,
                        reason=f"止损({pos.stop_price})",
                    )
                )
                closed += 1
                logger.info("模拟止损平仓 %s @ %.2f", pos.symbol, sell_price)
        db.commit()
        return {"checked": len(positions), "closed": closed}
    finally:
        db.close()


def list_positions() -> dict:
    """持仓列表（含浮盈浮亏）+ 组合统计。"""
    db = SessionLocal()
    try:
        positions = db.query(SimPosition).order_by(SimPosition.id.desc()).all()
        result = []
        total_mv = 0.0
        total_cost = 0.0
        for pos in positions:
            k = (
                db.query(KlineDaily)
                .filter(KlineDaily.ts_code == pos.ts_code)
                .order_by(KlineDaily.trade_date.desc())
                .first()
            )
            cur = k.close if k else None
            item = {
                "id": pos.id,
                "ts_code": pos.ts_code,
                "symbol": pos.symbol,
                "name": pos.name,
                "strategy": pos.strategy,
                "buy_date": pos.buy_date,
                "buy_price": pos.buy_price,
                "qty": pos.qty,
                "status": pos.status,
                "stop_price": pos.stop_price,
                "sell_date": pos.sell_date or "",
                "sell_price": pos.sell_price,
                "pnl_pct": pos.pnl_pct,  # 已实现
                "current": cur,
                "float_pnl_pct": round((cur - pos.buy_price) / pos.buy_price * 100, 2) if cur and pos.status == "open" else None,
            }
            result.append(item)
            if pos.status == "open" and cur:
                total_mv += cur * pos.qty
                total_cost += pos.buy_price * pos.qty
        summary = {
            "position_count": len([p for p in positions if p.status == "open"]),
            "closed_count": len([p for p in positions if p.status == "closed"]),
            "total_mv": round(total_mv, 2),
            "total_cost": round(total_cost, 2),
            "total_pnl": round(total_mv - total_cost, 2),
            "total_pnl_pct": round((total_mv - total_cost) / total_cost * 100, 2) if total_cost > 0 else 0.0,
        }
        return {"positions": result, "summary": summary}
    finally:
        db.close()


def list_trades(limit: int = 30) -> list[dict]:
    db = SessionLocal()
    try:
        rows = db.query(SimTrade).order_by(SimTrade.id.desc()).limit(limit).all()
        return [
            {
                "id": r.id,
                "symbol": r.symbol,
                "name": r.name,
                "strategy": r.strategy,
                "action": r.action,
                "price": r.price,
                "qty": r.qty,
                "trade_date": r.trade_date,
                "reason": r.reason,
            }
            for r in rows
        ]
    finally:
        db.close()
