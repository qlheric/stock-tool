"""P2 限售解禁风控服务：解禁冲击分级 + 未来 N 天解禁预警。"""
import datetime as dt

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.unlock import UnlockEvent

logger = get_logger("unlock_service", "data")

_HIGH = 5.0  # 高冲击阈值（占总股本 %）
_MID = 3.0  # 中冲击阈值（占总股本 %）


def unlock_risk(ratio: float | None) -> str:
    """解禁冲击分级：>=5 高冲击 / >=3 中冲击 / >0 低冲击 / 0 无影响 / None 未知。"""
    if ratio is None:
        return "未知"
    if ratio >= _HIGH:
        return "高冲击"
    if ratio >= _MID:
        return "中冲击"
    if ratio > 0:
        return "低冲击"
    return "无影响"


def unlock_warnings(rows: list[dict], days: int = 30) -> dict:
    """纯函数：过滤未来 days 天内的解禁行，按 ratio 降序给出前 30 条预警。

    入参行含 ratio/free_date/name/symbol；返回
    {"total","high_count"(>=5%),"mid_count"(3-5%),"top"(每行附 risk 字段的前30条)}。
    """
    today = dt.date.today()
    end = today + dt.timedelta(days=days)
    today_s = today.strftime("%Y-%m-%d")
    end_s = end.strftime("%Y-%m-%d")

    future = [r for r in rows if today_s <= r.get("free_date", "") <= end_s]
    future.sort(key=lambda r: r.get("ratio") or 0.0, reverse=True)

    high_count = sum(1 for r in future if (r.get("ratio") or 0.0) >= _HIGH)
    mid_count = sum(1 for r in future if _MID <= (r.get("ratio") or 0.0) < _HIGH)

    top = future[:30]
    for r in top:
        r["risk"] = unlock_risk(r.get("ratio"))

    return {
        "total": len(future),
        "high_count": high_count,
        "mid_count": mid_count,
        "top": top,
    }


def _row_to_dict(row: UnlockEvent) -> dict:
    return {
        "symbol": row.symbol,
        "name": row.name,
        "free_date": row.free_date,
        "free_type": row.free_type,
        "shares": row.shares,
        "able_shares": row.able_shares,
        "ratio": row.ratio,
    }


def get_unlock_warnings(days: int = 30) -> dict:
    """DB 查询未来 days 天内的解禁区间，交 unlock_warnings 纯函数分级。"""
    today = dt.date.today().strftime("%Y-%m-%d")
    end = (dt.date.today() + dt.timedelta(days=days)).strftime("%Y-%m-%d")
    db = SessionLocal()
    try:
        rows = (
            db.query(UnlockEvent)
            .filter(UnlockEvent.free_date >= today, UnlockEvent.free_date <= end)
            .all()
        )
        data = [_row_to_dict(r) for r in rows]
    finally:
        db.close()
    return unlock_warnings(data, days)


def get_stock_unlocks(symbol: str) -> list[dict]:
    """单股解禁历史（全部，按解禁日降序）。"""
    db = SessionLocal()
    try:
        rows = (
            db.query(UnlockEvent)
            .filter(UnlockEvent.symbol == symbol)
            .order_by(UnlockEvent.free_date.desc())
            .all()
        )
        return [_row_to_dict(r) for r in rows]
    finally:
        db.close()
