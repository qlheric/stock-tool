"""东财概念板块 / 成分股 API 路由（concept_board / concept_member）。

与 market_struct 的 /concepts（同花顺概念指数 concept_daily）区分：
本路由为东财概念板块成分股映射（concept_board/concept_member），
是两级进化架构"板块内单独进化"的板块粒度数据。
"""
import datetime as dt

from fastapi import APIRouter, Query

from app.core.database import SessionLocal
from app.models.concept import ConceptBoard, ConceptMember
from sqlalchemy import text

router = APIRouter(prefix="/concept", tags=["concept"])


@router.get("/boards")
def boards(trade_date: str = Query("", description="YYYY-MM-DD，默认最新")):
    """东财概念板块列表（当日表现：涨幅/领涨/涨跌家数）。"""
    db = SessionLocal()
    try:
        if not trade_date:
            trade_date = db.execute(text("SELECT MAX(trade_date) FROM concept_board")).scalar()
        rows = db.execute(
            text("SELECT concept_code,concept_name,pct_chg,lead_stock,up_count,down_count FROM concept_board WHERE trade_date=:d ORDER BY pct_chg DESC"),
            {"d": trade_date},
        ).fetchall()
        return {"code": 0, "msg": "ok", "data": {
            "trade_date": trade_date,
            "boards": [
                {"concept_code": r[0], "concept_name": r[1], "pct_chg": r[2],
                 "lead_stock": r[3] or "", "up_count": r[4], "down_count": r[5]}
                for r in rows
            ],
        }}
    finally:
        db.close()


@router.get("/members")
def members(concept_code: str = Query(...), trade_date: str = Query("", description="默认最新")):
    """某概念板块成分股。"""
    db = SessionLocal()
    try:
        if not trade_date:
            trade_date = db.execute(text("SELECT MAX(trade_date) FROM concept_member WHERE concept_code=:c"), {"c": concept_code}).scalar()
        rows = db.execute(
            text("SELECT symbol,name,pct_chg FROM concept_member WHERE concept_code=:c AND trade_date=:d ORDER BY pct_chg DESC"),
            {"c": concept_code, "d": trade_date},
        ).fetchall()
        return {"code": 0, "msg": "ok", "data": {
            "concept_code": concept_code, "trade_date": trade_date,
            "members": [{"symbol": r[0], "name": r[1], "pct_chg": r[2]} for r in rows],
        }}
    finally:
        db.close()


@router.get("/stocks")
def stocks(symbol: str = Query(...), trade_date: str = Query("", description="默认最新")):
    """某股票所属的所有概念板块（反向映射，供个股页/选股用）。"""
    db = SessionLocal()
    try:
        if not trade_date:
            trade_date = db.execute(text("SELECT MAX(trade_date) FROM concept_member WHERE symbol=:s"), {"s": symbol}).scalar()
        rows = db.execute(
            text("SELECT concept_code,concept_name FROM concept_member WHERE symbol=:s AND trade_date=:d"),
            {"s": symbol, "d": trade_date},
        ).fetchall()
        return {"code": 0, "msg": "ok", "data": {
            "symbol": symbol, "trade_date": trade_date,
            "concepts": [{"concept_code": r[0], "concept_name": r[1]} for r in rows],
        }}
    finally:
        db.close()


@router.post("/refresh")
def refresh():
    """手动触发概念板块+成分股采集。"""
    try:
        from app.services.concept_service import run_concept_refresh

        result = run_concept_refresh()
        return {"code": 0, "msg": "ok", "data": result}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"概念刷新失败: {exc}", "data": None}
