"""影子策略（CH-3 中证1000 指增）展示 API。

数据源：scripts/enhanced_index_shadow.py / enhanced_index_nav.py 落库的两张裸表
（enhanced_index_shadow / enhanced_index_nav），独立于 18 策略进化链，只读展示。
"""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app.core.database import SessionLocal

router = APIRouter(prefix="/shadow", tags=["shadow"])


@router.get("/nav")
def shadow_nav():
    """净值序列：策略/基准/超额 的逐日收益 + 累计净值（从 1.0 起）。"""
    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT trade_date, strategy_ret, benchmark_ret, excess_ret "
            "FROM enhanced_index_nav ORDER BY trade_date")).fetchall()
        data = []
        s = b = e = 0.0
        for d, sr, br, er in rows:
            s += sr or 0.0
            b += br or 0.0
            e += er or 0.0
            data.append({
                "trade_date": d,
                "strategy_ret": round(sr or 0.0, 4),
                "benchmark_ret": round(br or 0.0, 4),
                "excess_ret": round(er or 0.0, 4),
                "strategy_nav": round(1 + s / 100.0, 6),
                "benchmark_nav": round(1 + b / 100.0, 6),
                "excess_nav": round(1 + e / 100.0, 6),
            })
        return {"code": 0, "msg": "ok", "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"影子净值获取失败: {exc}", "data": None}
    finally:
        db.close()


@router.get("/holdings")
def shadow_holdings(limit: int = 20):
    """最新调仓日持仓（权重降序 top limit）+ 调仓日 + 持仓只数。"""
    db = SessionLocal()
    try:
        meta = db.execute(text(
            "SELECT trade_date, COUNT(*), ROUND(SUM(weight), 6) FROM enhanced_index_shadow "
            "GROUP BY trade_date ORDER BY trade_date DESC LIMIT 1")).fetchone()
        if not meta:
            return {"code": 0, "msg": "ok", "data": {"trade_date": None, "count": 0, "weight_sum": 0, "top": []}}
        trade_date, count, wsum = meta
        top = db.execute(text(
            "SELECT ts_code, weight FROM enhanced_index_shadow WHERE trade_date=:d "
            "ORDER BY weight DESC LIMIT :n"), {"d": trade_date, "n": limit}).fetchall()
        return {"code": 0, "msg": "ok", "data": {
            "trade_date": trade_date, "count": count, "weight_sum": wsum,
            "top": [{"ts_code": t, "weight": round(w, 4)} for t, w in top],
        }}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"影子持仓获取失败: {exc}", "data": None}
    finally:
        db.close()
