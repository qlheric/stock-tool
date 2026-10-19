# -*- coding: utf-8 -*-
"""当天决策台 API（第四步前端重构：可视化看盘 + 当天选股/预告方向/新闻发酵）。

数据源全部复用已落库的表：
- 预告方向：financial_forecast（业绩预告，Beta 4.0 step① 落库，含 type 预增/预减/扭亏/首亏等）
- 当天选股：morning_pick / tail_pick / enhanced_index_shadow（选股结果）
- 新闻发酵：news_flash（快讯，当天重要新闻）
"""
from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app.core.database import SessionLocal

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/forecast-direction")
def forecast_direction(days: int = 7):
    """近 N 天业绩预告方向分布 + 明细（预增/预减/扭亏/首亏/续亏/略增/略减等）。

    数据源 = financial_forecast（业绩预告，按 ann_date 过滤），point-in-time 用披露日。
    """
    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT ts_code, end_date, ann_date, type, p_change_min, p_change_max, "
            "       net_profit_min, net_profit_max "
            "FROM financial_forecast "
            "WHERE ann_date >= date('now', :d) "
            "ORDER BY ann_date DESC, COALESCE(p_change_max, -999) DESC"
        ), {"d": f"-{days} day"}).fetchall()
        dist: dict[str, int] = {}
        for r in rows:
            t = r[3] or "其他"
            dist[t] = dist.get(t, 0) + 1
        # 按「预增>扭亏>略增>续盈>续亏>略减>预减>首亏>减亏>增亏>不确定」排序（利好在前）
        order = ["预增", "扭亏", "略增", "续盈", "续亏", "略减", "预减", "首亏", "减亏", "增亏", "不确定"]
        dist_sorted = {k: dist[k] for k in order if k in dist}
        dist_sorted.update({k: v for k, v in dist.items() if k not in order})
        detail = [
            {"ts_code": r[0], "end_date": r[1], "ann_date": r[2], "type": r[3],
             "p_change_min": r[4], "p_change_max": r[5],
             "net_profit_min": r[6], "net_profit_max": r[7]}
            for r in rows[:40]
        ]
        return {"code": 0, "msg": "ok", "data": {
            "days": days, "count": len(rows), "distribution": dist_sorted, "detail": detail,
        }}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"预告方向获取失败: {exc}", "data": None}
    finally:
        db.close()


@router.get("/today")
def today(days: int = 7):
    """当天决策台聚合：预告方向 + 当天选股计数 + 当天新闻（前端决策台一次拿全）。"""
    db = SessionLocal()
    try:
        # 1. 预告方向（复用同口径）
        fc_rows = db.execute(text(
            "SELECT COUNT(*), type FROM financial_forecast "
            "WHERE ann_date >= date('now', :d) GROUP BY type"
        ), {"d": f"-{days} day"}).fetchall()
        forecast = {t: c for c, t in fc_rows}

        # 2. 当天选股计数（morning/tail 最近交易日）
        morning = db.execute(text(
            "SELECT pick_date, COUNT(*) FROM morning_pick GROUP BY pick_date "
            "ORDER BY pick_date DESC LIMIT 1")).fetchone()
        tail = db.execute(text(
            "SELECT pick_date, COUNT(*) FROM tail_pick GROUP BY pick_date "
            "ORDER BY pick_date DESC LIMIT 1")).fetchone()
        shadow = db.execute(text(
            "SELECT trade_date, COUNT(*) FROM enhanced_index_shadow GROUP BY trade_date "
            "ORDER BY trade_date DESC LIMIT 1")).fetchone()

        # 3. 当天新闻（快讯最近 N 天，按重要度/时间取 top）
        news = db.execute(text(
            "SELECT title, publish_time FROM news_flash "
            "WHERE publish_time >= datetime('now', :d) ORDER BY publish_time DESC LIMIT 10"
        ), {"d": f"-{days} day"}).fetchall()

        return {"code": 0, "msg": "ok", "data": {
            "forecast_distribution": forecast,
            "picks": {
                "morning": {"trade_date": morning[0] if morning else None, "count": morning[1] if morning else 0},
                "tail": {"trade_date": tail[0] if tail else None, "count": tail[1] if tail else 0},
                "shadow": {"trade_date": shadow[0] if shadow else None, "count": shadow[1] if shadow else 0},
            },
            "news": [{"title": n[0], "publish_time": n[1]} for n in news],
        }}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"当天决策台获取失败: {exc}", "data": None}
    finally:
        db.close()


@router.get("/model-judgment")
def model_judgment(judge_date: str = ""):
    """当天（或指定日）的模型判断（claude + gpt 双模型，第五步）。"""
    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT judge_date, model, target, logic, risk, strategy_advice FROM model_judgment "
            "WHERE judge_date = COALESCE(NULLIF(:d, ''), (SELECT MAX(judge_date) FROM model_judgment)) "
            "ORDER BY model"
        ), {"d": judge_date}).fetchall()
        return {"code": 0, "msg": "ok", "data": [
            {"judge_date": r[0], "model": r[1], "target": r[2], "logic": r[3], "risk": r[4], "strategy_advice": r[5]}
            for r in rows
        ]}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"模型判断获取失败: {exc}", "data": None}
    finally:
        db.close()


@router.get("/winning-pick")
def winning_pick(pick_date: str = ""):
    """必胜候选（业绩验证因子 z-score 组合分排序 top，读 winning_pick）。"""
    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT pick_date, ts_code, name, rank, combo_score, gross_margin_qoq, contract_liab_yoy, "
            "       regime, stop_pct, position_cap "
            "FROM winning_pick "
            "WHERE pick_date = COALESCE(NULLIF(:d, ''), (SELECT MAX(pick_date) FROM winning_pick)) "
            "ORDER BY rank"
        ), {"d": pick_date}).fetchall()
        return {"code": 0, "msg": "ok", "data": [
            {"pick_date": r[0], "ts_code": r[1], "name": r[2], "rank": r[3],
             "combo_score": r[4], "gross_margin_qoq": r[5], "contract_liab_yoy": r[6],
             "regime": r[7], "stop_pct": r[8], "position_cap": r[9]}
            for r in rows
        ]}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"必胜候选获取失败: {exc}", "data": None}
    finally:
        db.close()


@router.get("/shadow-observation")
def shadow_observation():
    """影子观察验证（历史 top5 的 60 日收益 + 累计胜率 + 跑赢基准）。"""
    from app.services.shadow_observation import compute_shadow_observation

    return {"code": 0, "msg": "ok", "data": compute_shadow_observation()}


@router.get("/next-day-buy")
def next_day_buy():
    """次日买入候选（早盘宝最新选股日入选，短线开盘信号）。"""
    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT pick_date, ts_code, name, suggestion, direction FROM morning_pick "
            "WHERE pick_date = (SELECT MAX(pick_date) FROM morning_pick) ORDER BY ts_code"
        )).fetchall()
        return {"code": 0, "msg": "ok", "data": [
            {"pick_date": r[0], "ts_code": r[1], "name": r[2], "suggestion": r[3], "direction": r[4]}
            for r in rows
        ]}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"次日买入候选获取失败: {exc}", "data": None}
    finally:
        db.close()
