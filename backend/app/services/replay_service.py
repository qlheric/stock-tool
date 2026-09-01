# -*- coding: utf-8 -*-
"""历史回放引擎（任务12①，2026-09-01）：用历史日期回放技术面选股，产出分账回放样本。

目标：把「策略在历史某日会选中哪些股票」用**截至该日收盘（T 日）可见的数据**重算出来，
落库独立表 strategy_evolution_replay（与实盘 strategy_evolution 分账），供参数进化/能力验证；
权重下发仍只认实盘样本（对齐宁缺毋滥）。

防未来数据泄漏铁律：回放 T 日时，K 线/指标一律 `trade_date <= T` 截断；
次新股 / 指标历史门槛也按 T 日口径判断，绝不用「今天」的视角回看过去。
"""
import datetime as dt

from sqlalchemy import or_, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily
from app.models.replay import StrategyEvolutionReplay
from app.models.stock import StockBasic

logger = get_logger("replay", "calc")

# 可回放的技术面策略（条件全部基于日K/指标，不含实时竞价/盘中/财务因子）。
# bottom_reversal 含 news_not_negative，无历史新闻时 eval_condition 默认中性通过（会放宽，见报告）。
REPLAY_STRATEGIES = [
    "breakout", "pullback", "bottom_reversal", "trend_follow", "oversold_bounce", "momentum_mid",
]

HIT_3D_THRESHOLD = 3.0  # 达标：3 日涨幅 ≥3%（与 evolution_service 对齐）


def _now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _is_new_stock_asof(stock, asof_date: str) -> bool:
    """次新股判断（按回放日 T 口径，防未来泄漏：不能拿「今天」判断「过去是次新」）。"""
    try:
        if not stock.list_date:
            return False
        ld = dt.date.fromisoformat(stock.list_date)
        ad = dt.date.fromisoformat(asof_date)
        return (ad - ld).days <= 60
    except (ValueError, TypeError):
        return False


def _load_asof(db, ts_code: str, asof_date: str, kline_limit: int = 120, ind_limit: int = 60):
    """加载截至 asof_date 的 K 线与指标（升序；klines[-1] = asof 当日收盘）。"""
    krows = (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date <= asof_date)
            .order_by(KlineDaily.trade_date.desc())
            .limit(kline_limit)
        )
        .scalars()
        .all()
    )
    irows = (
        db.execute(
            select(IndicatorDaily)
            .where(IndicatorDaily.ts_code == ts_code, IndicatorDaily.trade_date <= asof_date)
            .order_by(IndicatorDaily.trade_date.desc())
            .limit(ind_limit)
        )
        .scalars()
        .all()
    )
    if not krows:
        return None, None
    klines = list(reversed(krows))
    indicators = {r.trade_date: r for r in reversed(irows)}
    return klines, indicators


def _tradable_universe(db, asof_date: str, min_bars: int = 60) -> set:
    """回放日 T 的可选股票池：截至 T 有 ≥min_bars 根指标历史的 ts_code（防未来泄漏）。"""
    from sqlalchemy import func

    rows = db.execute(
        select(IndicatorDaily.ts_code, func.count())
        .where(IndicatorDaily.trade_date <= asof_date)
        .group_by(IndicatorDaily.ts_code)
        .having(func.count() >= min_bars)
    ).all()
    return {r[0] for r in rows}


def _asof_emotion_phase(db, asof_date: str) -> str:
    """回放日 T 的情绪周期（历史 EmotionDaily 快照；无记录返回空）。"""
    from app.models.emotion import EmotionDaily

    row = db.execute(
        select(EmotionDaily).where(EmotionDaily.trade_date == asof_date)
    ).scalar_one_or_none()
    return (getattr(row, "emotion_phase", "") or "") if row is not None else ""


def replay_day(db, trade_date: str, strategy_ids: list[str] | None = None) -> dict:
    """回放历史日 trade_date 的选股（不落库），返回 {screener_<sid>: [records]}。

    只做「条件全命中」初选，不跑 _refine 深度精选——其依赖实时六维信号/资金流，历史无法还原。
    """
    from app.services.screener_service import STRATEGIES, _is_st, eval_condition

    strategy_ids = strategy_ids or REPLAY_STRATEGIES
    universe = _tradable_universe(db, trade_date)
    if not universe:
        return {}
    stock_map = {r.ts_code: r for r in db.execute(select(StockBasic)).scalars().all()}
    emotion_phase = _asof_emotion_phase(db, trade_date)

    # 逐只加载截至 T 的数据。ponytail: 逐只 2 次查询，全市场单日约 1.1 万查询；
    # 阶段1「全历史批量」回放应改为按日批量预加载（select ... where trade_date<=T 一次取全表），
    # 否则 500 交易日 × 1.1 万查询会非常慢。
    day_data: dict[str, tuple] = {}
    for ts_code in universe:
        stock = stock_map.get(ts_code)
        if not stock or not stock.is_active:
            continue
        if _is_st(stock.name) or _is_new_stock_asof(stock, trade_date):
            continue
        klines, indicators = _load_asof(db, ts_code, trade_date)
        if not klines or not indicators:
            continue
        if klines[-1].trade_date != trade_date:  # T 日停牌/无K线 → 跳过
            continue
        day_data[ts_code] = (stock, klines, indicators)

    out: dict[str, list[dict]] = {}
    for sid in strategy_ids:
        if sid not in STRATEGIES:
            continue
        conds = STRATEGIES[sid]["conditions"]
        recs = []
        for ts_code, (stock, klines, indicators) in day_data.items():
            ok_all = True
            for c in conds:
                ok, _ = eval_condition(c, klines, indicators)
                if not ok:
                    ok_all = False
                    break
            if not ok_all:
                continue
            recs.append(
                {
                    "strategy_type": f"screener_{sid}",
                    "symbol": stock.symbol,
                    "ts_code": ts_code,
                    "name": stock.name,
                    "score": len(conds),
                    "emotion_phase": emotion_phase,
                    "factors": "{}",
                }
            )
        out[f"screener_{sid}"] = recs
    return out


def _trade_dates_between(start: str, end: str) -> list[str]:
    """闭区间 [start, end] 内的交易日列表（按 K 线去重，升序）。"""
    db = SessionLocal()
    try:
        rows = db.execute(
            select(KlineDaily.trade_date).distinct()
            .where(KlineDaily.trade_date >= start, KlineDaily.trade_date <= end)
            .order_by(KlineDaily.trade_date.asc())
        ).all()
        return [r[0] for r in rows]
    finally:
        db.close()


def run_replay(start_date: str, end_date: str, strategy_ids: list[str] | None = None) -> dict:
    """批量回放 [start_date, end_date] 每个交易日，幂等 upsert 落库 replay 表。"""
    strategy_ids = strategy_ids or REPLAY_STRATEGIES
    dates = _trade_dates_between(start_date, end_date)
    db = SessionLocal()
    recorded = 0
    try:
        for d in dates:
            day = replay_day(db, d, strategy_ids)
            for stype, recs in day.items():
                for rec in recs:
                    exists = (
                        db.query(StrategyEvolutionReplay)
                        .filter(
                            StrategyEvolutionReplay.trade_date == d,
                            StrategyEvolutionReplay.strategy_type == stype,
                            StrategyEvolutionReplay.symbol == rec["symbol"],
                        )
                        .first()
                    )
                    if exists:
                        continue
                    db.add(
                        StrategyEvolutionReplay(
                            trade_date=d,
                            strategy_type=stype,
                            symbol=rec["symbol"],
                            ts_code=rec["ts_code"],
                            name=rec["name"],
                            score=rec["score"],
                            emotion_phase=rec["emotion_phase"],
                            environment="全部",
                            factors=rec["factors"],
                            created_at=_now(),
                        )
                    )
                    recorded += 1
            db.commit()
            logger.info("回放 %s 完成，累计 %d 条", d, recorded)
        return {"dates": len(dates), "recorded": recorded, "from": start_date, "to": end_date}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("回放失败: %s", exc)
        return {"error": str(exc)}
    finally:
        db.close()


def _next_kline(db, ts_code: str, base_date: str, offset: int):
    """选股日 base_date 后第 offset 个交易日的 K 线（base_date 当日为第 0 天）。"""
    rows = (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date > base_date)
            .order_by(KlineDaily.trade_date.asc())
            .limit(offset)
        )
        .scalars()
        .all()
    )
    return rows[offset - 1] if len(rows) >= offset else None


def backfill_replay() -> int:
    """回填回放样本的 1/3/5 日表现（对齐 evolution_service.backfill_evolution 口径）。"""
    from app.services.evolution_service import _resolve_ts

    db = SessionLocal()
    try:
        pending = (
            db.query(StrategyEvolutionReplay)
            .filter(
                or_(
                    StrategyEvolutionReplay.pct_1d.is_(None),
                    StrategyEvolutionReplay.pct_3d.is_(None),
                    StrategyEvolutionReplay.pct_5d.is_(None),
                )
            )
            .order_by(StrategyEvolutionReplay.trade_date.asc())
            .all()
        )
        filled = 0
        for ev in pending:
            ts = ev.ts_code or _resolve_ts(ev.symbol)
            if not ts:
                continue
            sel_row = (
                db.execute(
                    select(KlineDaily).where(
                        KlineDaily.ts_code == ts, KlineDaily.trade_date == ev.trade_date
                    )
                )
                .scalar_one_or_none()
            )
            if sel_row is None or not sel_row.close:
                continue
            sel_close = sel_row.close
            k1 = _next_kline(db, ts, ev.trade_date, 1)
            k3 = _next_kline(db, ts, ev.trade_date, 3)
            k5 = _next_kline(db, ts, ev.trade_date, 5)
            if k1 and k1.close:
                ev.pct_1d = round((k1.close - sel_close) / sel_close * 100, 2)
            if k3 and k3.close:
                ev.pct_3d = round((k3.close - sel_close) / sel_close * 100, 2)
                ev.win_3d = 1 if ev.pct_3d > 0 else 0
                ev.hit_3d = 1 if ev.pct_3d >= HIT_3D_THRESHOLD else 0
            if k5 and k5.close:
                ev.pct_5d = round((k5.close - sel_close) / sel_close * 100, 2)
            filled += 1
            if filled % 100 == 0:
                db.flush()
        db.commit()
        if filled:
            logger.info("回放-回填：%d 条", filled)
        return filled
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("回放-回填失败: %s", exc)
        return 0
    finally:
        db.close()
