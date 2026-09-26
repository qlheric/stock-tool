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
from app.services.forward_return import forward_return_pct

logger = get_logger("replay", "calc")

# 可回放的技术面策略（条件全部基于日K/指标，不含实时竞价/盘中/财务因子）。
# bottom_reversal 含 news_not_negative，无历史新闻时 eval_condition 默认中性通过（会放宽，见报告）。
REPLAY_STRATEGIES = [
    "breakout", "pullback", "bottom_reversal", "trend_follow", "oversold_bounce", "momentum_mid",
]

HIT_3D_THRESHOLD = 3.0  # 达标：3 日涨幅 ≥3%（与 evolution_service 对齐）

# 回填分批提交行数（2026-09-26 加）：12 万行实测 ≈82 秒，单事务会长时间持写锁挡住其它 job
# —— 切短事务。取值 5000 ≈ 一个截面 ≈3.4 秒；改大/改小只影响锁持有粒度，不影响结果（幂等）。
_BACKFILL_COMMIT_EVERY = 5000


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
    from app.services.screener_service import STRATEGIES, eval_condition, is_excluded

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
        if is_excluded(stock.name) or _is_new_stock_asof(stock, trade_date):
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


def run_replay(start_date: str, end_date: str, strategy_ids: list[str] | None = None, batch_id: str = "") -> dict:
    """批量回放 [start_date, end_date] 每个交易日，幂等 upsert 落库 replay 表。

    batch_id：分账批次标识（派单 20260910-2315），可整体回滚/对比；不传时默认 `r<start>_<end>`。
    """
    strategy_ids = strategy_ids or REPLAY_STRATEGIES
    batch_id = batch_id or f"r{start_date}_{end_date}"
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
                            replay_batch=batch_id,
                            factor_snapshot="{}",  # 回放 v1 初选不落因子值，因子值由因子试错骨架单独算
                            created_at=_now(),
                        )
                    )
                    recorded += 1
            db.commit()
            logger.info("回放 %s 完成，累计 %d 条", d, recorded)
        return {"dates": len(dates), "recorded": recorded, "from": start_date, "to": end_date, "batch_id": batch_id}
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


def _next_klines(db, ts_code: str, base_date: str, n: int):
    """选股日 base_date **之后**的前 n 个交易日 K 线（升序，供前向收益累乘）。"""
    return (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date > base_date)
            .order_by(KlineDaily.trade_date.asc())
            .limit(n)
        )
        .scalars()
        .all()
    )


def backfill_replay() -> int:
    """回填回放样本的 1/3/5 日表现（对齐 evolution_service.backfill_evolution 口径）。

    **分批提交（2026-09-26 加，背景：E3 标签段）**：原实现只在末尾 `commit` 一次 —— 首次
    积压 12 万行时实测 ≈`82` 秒（`0.68 ms/行`，5178 行/截面）**全程持写事务**，会挡住同一
    SQLite 库上的心跳/采集等写 job。本函数**幂等**（只填 `pct_*` 为空的列，中断后重跑即续），
    不需要单事务原子性 ⇒ 切成每 `_BACKFILL_COMMIT_EVERY` 行一个短事务（单批 ≈`3.4` 秒）。
    配套 `expire_on_commit = False`：否则每次 commit 后 ORM 对象过期，下一行读 `ev.ts_code` /
    `ev.trade_date` 会各触发一次 refresh SELECT（12 万行 → 24 万次多余查询）。
    """
    from app.services.evolution_service import _resolve_ts

    db = SessionLocal()
    db.expire_on_commit = False   # 见 docstring：分批 commit 时不让对象过期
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
            # pct_N = 选股日后 N 个交易日的累计收益（复权红线：Π(1+pct_chg/100)，禁 close 比值）
            # 口径与 evolution_service.backfill_evolution 对齐；依据 decisions/2026-09-11-price-caliber-adjustment.md
            kl = _next_klines(db, ts, ev.trade_date, 5)
            # 🔴 判据守卫（2026-09-14 DSH 立，与 evolution_service/tail/watch 对齐）：取不到值就不写
            _v1 = forward_return_pct(kl, 1)
            if _v1 is not None:
                ev.pct_1d = _v1
            _v3 = forward_return_pct(kl, 3)
            if _v3 is not None:
                ev.pct_3d = _v3
                ev.win_3d = 1 if _v3 > 0 else 0
                ev.hit_3d = 1 if _v3 >= HIT_3D_THRESHOLD else 0
            _v5 = forward_return_pct(kl, 5)
            if _v5 is not None:
                ev.pct_5d = _v5
            filled += 1
            if filled % 100 == 0:
                db.flush()
            if filled % _BACKFILL_COMMIT_EVERY == 0:
                db.commit()   # 分批提交：切掉长写事务，见函数 docstring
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
