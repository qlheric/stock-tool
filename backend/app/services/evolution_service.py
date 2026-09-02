"""策略自我进化服务：每日选股快照 → 回填实际表现 → 提炼技能 → 驱动选股。

闭环（随每日数据不断自我进化）：
1. record_daily_strategies()：每日复盘后（16:00）记录当日各策略选股
   （早盘宝/尾盘宝锁定结果、选股器策略、建仓候选）+ 环境快照（牛熊震荡/情绪/闸门）
2. backfill_evolution()：对已过期的记录回填 1/3/5 日实际表现（K 线）
3. refine_skills()：按"环境 × 策略"分组统计胜率/达标率 → 提炼/更新进化技能
   - 强化：样本≥10 且 3日胜率≥55% 且 达标率≥40%
   - 稳定：样本≥10 且 3日胜率≥45%
   - 观察：样本不足
   - 淘汰：样本≥10 且 3日胜率<40%
4. skill_weights()：把技能状态映射为选股加成（供建仓候选加权，可选接入）
"""
import datetime as dt
import json

from sqlalchemy import or_, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.evolution import EvolutionSkill, StrategyEvolution
from app.models.kline import KlineDaily

logger = get_logger("evolution", "calc")

# 达标标准：3 日涨幅 ≥3% 视为"达标"（波段收益底线）
HIT_3D_THRESHOLD = 3.0
# 提炼门槛：样本数
MIN_SAMPLES = 10
# 淘汰判定最小样本：单日样本（如某策略当日全亏）不足以判定"策略差"，需 ≥2 天样本
ELIMINATE_MIN_SAMPLES = 20


def _now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _snapshot_environment(db) -> dict:
    """当日环境快照（市场环境/情绪/赚钱效应闸门）。"""
    env = {"environment": "震荡", "emotion_phase": "", "gate": ""}
    try:
        from app.services.market_environment_service import get_market_environment

        env_data = get_market_environment()
        env["environment"] = env_data.get("env", "震荡")
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.models.emotion import EmotionDaily

        emo = db.execute(select(EmotionDaily).order_by(EmotionDaily.trade_date.desc()).limit(1)).scalar_one_or_none()
        if emo is not None:
            env["emotion_phase"] = getattr(emo, "emotion_phase", "") or ""
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.services.money_effect_gate import get_market_gate

        g = get_market_gate()
        if not g.get("is_pending"):
            env["gate"] = g.get("gate", "")
    except Exception:  # noqa: BLE001
        pass
    return env


def record_daily_strategies() -> dict:
    """记录当日各策略选股快照（幂等 upsert）。收盘后运行（16:00）。"""
    from app.utils.trade_calendar import is_trade_day

    today = dt.date.today().isoformat()
    if not is_trade_day(today):
        return {"date": today, "recorded": 0, "skipped": "非交易日"}

    env = {}
    db = SessionLocal()
    try:
        env = _snapshot_environment(db)
        records: list[dict] = []

        # 1. 早盘宝（盘前宝锁定结果）—— 关联 morning_pick 填充竞价因子，
        #    供"竞价能力维度独立进化"（按功能属性分组，如量比抢筹/高开/主力流入）。
        try:
            locked = _load_locked("morning", today)
            for it in (locked.get("results") or [])[:10]:
                dims = _morning_dims(db, it.get("symbol"), today)
                records.append(
                    {
                        "strategy_type": "morning",
                        "symbol": it.get("symbol"),
                        "ts_code": it.get("ts_code") or "",
                        "name": it.get("name", ""),
                        "score": it.get("refine_score") or it.get("score"),
                        "direction": it.get("direction", ""),
                        "confidence": it.get("confidence", ""),
                        "trend_level": it.get("trend_level"),
                        "signal_score": it.get("signal_score"),
                        "factors": json.dumps({"morning_dims": dims}, ensure_ascii=False),
                        **_risk_fields(it),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-早盘宝记录失败: %s", exc)

        # 2. 尾盘宝（锁定结果）—— 关联 tail_pick 填充能力维度因子，
        #    供"尾盘宝能力维度独立进化"（tail_dim，2026-08-29 D6①，仿 morning_dim）。
        try:
            locked = _load_locked("tail", today)
            for it in (locked.get("results") or [])[:10]:
                dims = _tail_dims(db, it.get("symbol"), today)
                records.append(
                    {
                        "strategy_type": "tail",
                        "symbol": it.get("symbol"),
                        "ts_code": it.get("ts_code") or "",
                        "name": it.get("name", ""),
                        "score": it.get("composite_score") or it.get("score"),
                        "direction": it.get("direction", ""),
                        "confidence": it.get("confidence", ""),
                        "trend_level": it.get("trend_level"),
                        "signal_score": it.get("signal_score"),
                        "factors": json.dumps({"tail_dims": dims}, ensure_ascii=False),
                        **_risk_fields(it),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-尾盘宝记录失败: %s", exc)

        # 3. 选股器核心策略（收盘后扫描，K 线已定，公平）
        try:
            from app.services.screener_service import CORE_EVOLUTION_STRATEGIES, run_screener

            for sid in CORE_EVOLUTION_STRATEGIES:
                r = run_screener(strategy_id=sid, limit=10)
                for it in r["results"]:
                    records.append(
                        {
                            "strategy_type": f"screener_{sid}",
                            "symbol": it.get("symbol"),
                            "ts_code": it.get("ts_code") or "",
                            "name": it.get("name", ""),
                            "score": it.get("refine_score"),
                            "direction": it.get("direction", ""),
                            "confidence": it.get("confidence", ""),
                            "trend_level": it.get("trend_level"),
                            "signal_score": it.get("signal_score"),
                        }
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-选股器记录失败: %s", exc)

        # 3.5 行业精选（全项目选股板块之一）：成分数 TOP5 行业 × 各 top3 潜质股
        try:
            from app.services.screener_service import list_industries, run_industry_screener

            top_industries = list_industries()[:5]
            for ind in top_industries:
                ind_name = ind.get("industry")
                if not ind_name:
                    continue
                try:
                    r = run_industry_screener(ind_name, limit=3)
                    for it in r.get("results", [])[:3]:
                        records.append(
                            {
                                "strategy_type": "industry",
                                "symbol": it.get("symbol"),
                                "ts_code": it.get("ts_code") or "",
                                "name": it.get("name", ""),
                                "score": it.get("refine_score"),
                                "direction": it.get("direction", ""),
                                "confidence": it.get("confidence", ""),
                                "trend_level": it.get("trend_level"),
                                "signal_score": it.get("signal_score"),
                                "factors": json.dumps({"industry": ind_name}, ensure_ascii=False),
                            }
                        )
                except Exception as exc2:  # noqa: BLE001
                    logger.warning("进化-行业精选 %s 失败: %s", ind_name, exc2)
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-行业精选记录失败: %s", exc)

        # 3.6 微龙战法（产业研究型选股）：读当日 dragon_pick 记录（页面触发生成时）
        try:
            from app.models.dragon_pick import DragonPick

            dragons = db.query(DragonPick).filter(DragonPick.pick_date == today).all()
            for d in dragons[:10]:
                records.append(
                    {
                        "strategy_type": "microdragon",
                        "symbol": d.symbol,
                        "ts_code": d.ts_code,
                        "name": d.name,
                        "score": d.score,
                        "direction": getattr(d, "direction", "") or "",
                        "confidence": getattr(d, "confidence", "") or "",
                        "trend_level": 0,
                        "signal_score": None,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-微龙记录失败: %s", exc)

        # 3.7 A杀反抽（独立进化战法）：观察池股票不进主策略进化（有专属进化机制）
        # 观察池中当日触发"可布局"的标的记入 rebound_trigger，由 rebound 独立进化，
        # 不参与整体策略的 strategy_evolution（选股策略与整体分开）。

        # 3.8 明日关注（复盘多源组合）：读当日 watch_pick 记录（收盘后生成）
        try:
            from app.models.watch_pick import WatchPick

            watches = db.query(WatchPick).filter(WatchPick.watch_date == today).all()
            for w in watches[:10]:
                records.append(
                    {
                        "strategy_type": f"watch_{w.source}",
                        "symbol": w.symbol,
                        "ts_code": w.ts_code,
                        "name": w.name,
                        "score": w.refine_score or w.score,
                        "direction": "watch",
                        "confidence": "中",
                        "trend_level": 0,
                        "signal_score": w.refine_score or w.score,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-明日关注记录失败: %s", exc)

        # 4. 建仓候选（复盘 forecast，收盘后）
        try:
            from app.services.forecast_service import build_forecast

            fc = build_forecast()
            for c in (fc.get("candidates") or [])[:10]:
                records.append(
                    {
                        "strategy_type": "build_candidate",
                        "symbol": c.get("symbol"),
                        "ts_code": c.get("ts_code") or "",
                        "name": c.get("name", ""),
                        "score": c.get("build_score"),
                        "direction": c.get("direction", ""),
                        "confidence": c.get("confidence", ""),
                        "trend_level": (c.get("trend_level") or 0) if c.get("trend_level") is not None else 0,
                        "signal_score": c.get("signal_score"),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("进化-建仓候选记录失败: %s", exc)

        # 幂等 upsert 入库
        recorded = 0
        for rec in records:
            if not rec.get("symbol"):
                continue
            exists = (
                db.query(StrategyEvolution)
                .filter(
                    StrategyEvolution.trade_date == today,
                    StrategyEvolution.strategy_type == rec["strategy_type"],
                    StrategyEvolution.symbol == rec["symbol"],
                )
                .first()
            )
            if exists:
                continue
            db.add(
                StrategyEvolution(
                    trade_date=today,
                    strategy_type=rec["strategy_type"],
                    symbol=rec["symbol"],
                    ts_code=rec.get("ts_code") or "",
                    name=rec.get("name", ""),
                    score=rec.get("score"),
                    environment=env.get("environment", ""),
                    emotion_phase=env.get("emotion_phase", ""),
                    gate=env.get("gate", ""),
                    direction=rec.get("direction", ""),
                    confidence=rec.get("confidence", ""),
                    trend_level=rec.get("trend_level") or 0,
                    signal_score=rec.get("signal_score"),
                    factors=rec.get("factors") or json.dumps({}, ensure_ascii=False),
                    entry_price=rec.get("entry_price"),
                    stop_price=rec.get("stop_price"),
                    risk_pct=rec.get("risk_pct"),
                    created_at=_now(),
                )
            )
            recorded += 1
        db.commit()
        logger.info("进化-记录：%s 共 %d 条（环境 %s）", today, recorded, env.get("environment"))
        return {"date": today, "recorded": recorded, "environment": env.get("environment")}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("进化-记录失败: %s", exc)
        return {"date": today, "recorded": 0, "error": str(exc)}
    finally:
        db.close()


def _load_locked(name: str, today: str):
    """读当日锁定结果文件（morning/tail）。"""
    from app.core.config import DATA_DIR

    p = DATA_DIR / name / f"{name}_{today}.json"
    try:
        if p.exists():
            with p.open("r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:  # noqa: BLE001
        return {}
    return {}


def _risk_fields(it: dict) -> dict:
    """从选股条目提取 R-multiple 字段（D8⑤）：入场参考/止损/单笔风险%。

    entry 为 [lo, hi] 列表时取下沿；止损必须低于入场且两者为正才有效。
    """
    out = {"entry_price": None, "stop_price": None, "risk_pct": None}
    try:
        entry = it.get("entry")
        if isinstance(entry, (list, tuple)) and entry:
            entry = entry[0]
        stop = it.get("stop")
        e = float(entry) if entry else None
        s = float(stop) if stop else None
        if e and s and 0 < s < e:
            out["entry_price"] = round(e, 2)
            out["stop_price"] = round(s, 2)
            out["risk_pct"] = round((e - s) / e * 100, 2)
    except (TypeError, ValueError):
        pass
    return out


def _morning_dims(db, symbol: str, pick_date: str) -> dict:
    """早盘宝个股的竞价能力维度命中集合（供按功能属性独立进化）。

    从 morning_pick 读该股当日 factors（含 量比/高开/主力/5日主力/启动/吸筹/市值/趋势/赚钱效应 等），
    用 FACTOR_GROUPS 判定命中的能力维度，返回 {能力名: 1} 结构（命中集），
    使 master 可按"环境 × 竞价能力维度 × morning"分组进化。
    无法关联（无 morning_pick 记录）时返回空（视为"全部"维度）。
    """
    try:
        from app.models.morning_pick import MorningPick
        from app.services.morning_service import FACTOR_GROUPS

        row = db.execute(
            select(MorningPick).where(
                MorningPick.pick_date == pick_date, MorningPick.symbol == symbol
            )
        ).scalar_one_or_none()
        if row is None:
            return {}
        try:
            factors = json.loads(row.factors or "{}")
        except Exception:  # noqa: BLE001
            factors = {}
        dims = {}
        for fname, fkey, pred in FACTOR_GROUPS:
            try:
                v = factors.get(fkey)
                if pred(v):
                    dims[fname] = 1
            except Exception:  # noqa: BLE001
                continue
        return dims
    except Exception:  # noqa: BLE001
        return {}


def _tail_dims(db, symbol: str, pick_date: str) -> dict:
    """尾盘宝个股的能力维度命中集合（D6①，2026-08-29，仿 _morning_dims）。

    从 tail_pick.factors 读选股时落库的 tail_dims 命中集（含原始因子，可直接重算）；
    优先用落库的 tail_dims，缺失时按 TAIL_FACTOR_GROUPS 从原始因子重建。
    无法关联（无 tail_pick 记录/历史无 factors）返回空（视为"全部"维度）。
    """
    try:
        from app.models.tail_pick import TailPick
        from app.services.tail_service import TAIL_FACTOR_GROUPS

        row = db.execute(
            select(TailPick).where(
                TailPick.pick_date == pick_date, TailPick.symbol == symbol
            )
        ).scalar_one_or_none()
        if row is None:
            return {}
        try:
            factors = json.loads(row.factors or "{}")
        except Exception:  # noqa: BLE001
            factors = {}
        dims = factors.get("tail_dims") or {}
        if not dims:
            dims = {}
            for fname, fkey, pred in TAIL_FACTOR_GROUPS:
                try:
                    v = factors.get(fkey)
                    if pred(v):
                        dims[fname] = 1
                except Exception:  # noqa: BLE001
                    continue
        return dims
    except Exception:  # noqa: BLE001
        return {}


def _next_kline(db, ts_code: str, base_date: str, offset: int):
    """选股日 base_date 后第 offset 个交易日的 K 线（含 base_date 当日为第 0 天）。"""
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
    if len(rows) >= offset:
        return rows[offset - 1]
    return None


def backfill_evolution() -> int:
    """回填未回填记录的 1/3/5 日实际表现（按选股日 + 后续 K 线）。

    修复：pending 条件从「仅 pct_1d 为空」改为「pct_1d 或 pct_3d 任一为空」——
    否则 pct_1d 已回填的记录（如 8-17 选股）永远不会再进入队列，
    pct_3d/pct_5d 永远无法回填，导致中枢进化永远「暂无已回填样本」。
    """
    db = SessionLocal()
    try:
        pending = (
            db.query(StrategyEvolution)
            .filter(or_(StrategyEvolution.pct_1d.is_(None), StrategyEvolution.pct_3d.is_(None), StrategyEvolution.pct_5d.is_(None)))
            .order_by(StrategyEvolution.trade_date.asc())
            .all()
        )
        filled = 0
        for ev in pending:
            ts = ev.ts_code or _resolve_ts(ev.symbol)
            if not ts:
                continue
            sel_row = (
                db.execute(
                    select(KlineDaily)
                    .where(KlineDaily.ts_code == ts, KlineDaily.trade_date == ev.trade_date)
                )
                .scalar_one_or_none()
            )
            if sel_row is None or not sel_row.close:
                continue
            sel_close = sel_row.close
            # pct_N = 选股日后第 N 个交易日收盘 vs 选股日收盘
            k1 = _next_kline(db, ts, ev.trade_date, 1)
            k3 = _next_kline(db, ts, ev.trade_date, 3)
            k5 = _next_kline(db, ts, ev.trade_date, 5)
            if k1 and k1.close:
                ev.pct_1d = round((k1.close - sel_close) / sel_close * 100, 2)
                # R 倍数（D8⑤）：1 日收益 / 单笔风险%（风险=入场与止损的距离）
                if ev.pct_1d is not None and ev.risk_pct and ev.risk_pct > 0:
                    ev.r_1d = round(ev.pct_1d / ev.risk_pct, 2)
            if k3 and k3.close:
                ev.pct_3d = round((k3.close - sel_close) / sel_close * 100, 2)
                ev.win_3d = 1 if ev.pct_3d > 0 else 0
                ev.hit_3d = 1 if ev.pct_3d >= HIT_3D_THRESHOLD else 0
            if k5 and k5.close:
                ev.pct_5d = round((k5.close - sel_close) / sel_close * 100, 2)
            # max_5d（后续 5 个交易日内最高涨幅；满 5 个交易日才统计，统一用 high 口径）
            if k5 and k5.close:
                max_high = None
                for i in range(1, 6):
                    kk = _next_kline(db, ts, ev.trade_date, i)
                    if kk and kk.high:
                        p = (kk.high - sel_close) / sel_close * 100
                        if max_high is None or p > max_high:
                            max_high = p
                if max_high is not None:
                    ev.max_5d = round(max_high, 2)
            filled += 1
            if filled % 100 == 0:
                db.flush()
        db.commit()
        if filled:
            logger.info("进化-回填：%d 条", filled)
        return filled
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("进化-回填失败: %s", exc)
        return 0
    finally:
        db.close()


def _resolve_ts(symbol: str) -> str:
    """解析 6 位代码为 ts_code；按代码前导判断交易所，避免沪市被误判 .SZ。"""
    try:
        from app.services.stock_service import resolve_ts_code

        resolved = resolve_ts_code(symbol)
        if resolved:
            return resolved
    except Exception:  # noqa: BLE001
        pass
    s = str(symbol or "")
    if not s:
        return ""
    if s.startswith(("6", "9")):
        return f"{s}.SH"
    if s.startswith(("4", "8")):
        return f"{s}.BJ"
    return f"{s}.SZ"


def refine_skills() -> dict:
    """按 环境×策略 分组提炼技能（胜率/达标率 → 强化/稳定/观察/淘汰）。

    两级架构（2026-08-28）：L2 总技能 skill_key='all'（跨板块）+ L1 板块级技能
    skill_key='board:<板块>'（样本≥MIN_SAMPLES 才写，防碎样本噪声）。
    """
    from app.services.master_strategy_service import _board_of

    db = SessionLocal()
    try:
        updated = 0

        def _eval_items(items: list[StrategyEvolution], stype: str) -> tuple[int, float, float, float, list] | None:
            """按周期窗口评估，返回 (n, win_rate, hit_rate, avg3, items_e)；窗口未积累返回 None。"""
            from app.services.trading_style import eval_window

            win_meta = eval_window(stype)
            eval_field = win_meta["eval_field"]
            hit_field = win_meta["hit_field"]
            hit_thr = win_meta["hit_threshold"]
            items_e = [x for x in items if getattr(x, eval_field, None) is not None]
            n = len(items_e)
            if n == 0:
                return None
            wins = sum(1 for x in items_e if (getattr(x, eval_field, None) or 0) > 0)
            hits = sum(1 for x in items_e if (getattr(x, hit_field, None) or 0) >= hit_thr)
            avg3 = sum((x.pct_3d or 0) for x in items_e) / n
            return n, round(wins / n * 100, 1), round(hits / n * 100, 1), avg3, items_e

        def _expectancy(items_e: list[StrategyEvolution]) -> float | None:
            """E(R) 期望值（D8⑤，2026-08-30）：胜率×平均盈利R − 败率×1R。

            R-multiple（Van Tharp）：每笔结果以初始风险 1R 计。E(R)<0 = 负期望，
            任何仓位管理都救不活——"胜率会骗人，期望R不会"。r_1d 样本≥5 才计算。
            """
            rs = [x.r_1d for x in items_e if getattr(x, "r_1d", None) is not None]
            if len(rs) < 5:
                return None
            wins = [r for r in rs if r > 0]
            losses = [abs(r) for r in rs if r <= 0] or [1.0]
            win_rate = len(wins) / len(rs)
            avg_win = sum(wins) / len(wins) if wins else 0.0
            avg_loss = sum(losses) / len(losses)
            return round(win_rate * avg_win - (1 - win_rate) * avg_loss, 3)

        def _write_skill(env: str, stype: str, skill_key: str, items: list[StrategyEvolution],
                         min_samples: int = 0) -> int:
            """按 skill_key 计算并 upsert 一条技能；返回是否写入。"""
            from app.services.master_strategy_service import INDEPENDENT_FUNCTIONS, INDEPENDENT_TACTICS

            ev = _eval_items(items, stype)
            if ev is None:
                return 0
            n, win_rate_3d, hit_rate, avg3, items_e = ev
            if n < min_samples:
                return 0
            if stype in INDEPENDENT_TACTICS or (stype in INDEPENDENT_FUNCTIONS and skill_key == "all"):
                # 独立战法 / 独立功能整体层：状态"独立"、权重中性 1.0（仅参考记录，不进终极进化判定）
                status, weight = "独立", 1.0
            elif n >= MIN_SAMPLES:
                if win_rate_3d >= 55 and hit_rate >= 40:
                    status, weight = "强化", 1.3
                elif win_rate_3d >= 45:
                    status, weight = "稳定", 1.0
                elif win_rate_3d < 40 and n >= ELIMINATE_MIN_SAMPLES:
                    status, weight = "淘汰", 0.3
                else:
                    status, weight = "观察", 0.8
            else:
                status, weight = "观察", 0.8
            # E(R) 期望值评估（D8⑤，2026-08-30）：负期望强制降为观察——胜率会骗人、期望R不会。
            # 只降不升（保守）：E(R)≥0.15 的强化判定等数据积累后按回测固化（宁缺毋滥）。
            er_note = ""
            er = _expectancy(items_e)
            if er is not None:
                er_note = f" / E(R)={er:+.2f}R"
                if er < 0 and status in ("强化", "稳定"):
                    status, weight = "观察", 0.8
                    er_note += "（负期望，强制观察）"
            skill_name = f"{env}市 · {stype}" + (f" · {skill_key}" if skill_key != "all" else "")
            desc = (
                f"环境={env}，策略={stype}，技能={skill_key}，样本 {n}："
                f"3日胜率 {win_rate_3d}% / 达标率 {hit_rate}% / 均收益 {avg3:+.2f}%{er_note}"
            )
            exist = (
                db.query(EvolutionSkill)
                .filter(
                    EvolutionSkill.environment == env,
                    EvolutionSkill.strategy_type == stype,
                    EvolutionSkill.skill_key == skill_key,
                )
                .first()
            )
            if exist:
                exist.sample_count = n
                exist.win_rate_3d = win_rate_3d
                exist.hit_rate_3d = hit_rate
                exist.avg_3d = round(avg3, 2)
                exist.status = status
                exist.weight = weight
                exist.description = desc
                exist.last_updated = _now()
            else:
                db.add(
                    EvolutionSkill(
                        environment=env, strategy_type=stype, skill_key=skill_key,
                        skill_name=skill_name, description=desc,
                        criteria=json.dumps({"hit_3d_threshold": HIT_3D_THRESHOLD, "min_samples": MIN_SAMPLES}, ensure_ascii=False),
                        sample_count=n, win_rate_3d=win_rate_3d, hit_rate_3d=hit_rate,
                        avg_3d=round(avg3, 2), status=status, weight=weight, last_updated=_now(),
                    )
                )
            return 1

        # 分组：environment + strategy_type（L2 总技能）
        groups: dict[tuple[str, str], list[StrategyEvolution]] = {}
        for ev in (
            db.query(StrategyEvolution)
            .filter(StrategyEvolution.pct_3d.isnot(None))
            .all()
        ):
            key = (ev.environment or "全部", ev.strategy_type)
            groups.setdefault(key, []).append(ev)

        for (env, stype), items in groups.items():
            updated += _write_skill(env, stype, "all", items, min_samples=0)

            # L1 板块级技能（真实板块；morning_dim/全部 不重复写）
            board_groups: dict[str, list[StrategyEvolution]] = {}
            for ev in items:
                if stype == "industry":
                    try:
                        bd = json.loads(ev.factors or "{}").get("industry", "全部")
                    except Exception:  # noqa: BLE001
                        bd = "全部"
                elif stype == "morning":
                    dims = {}
                    try:
                        dims = json.loads(ev.factors or "{}").get("morning_dims", {})
                    except Exception:  # noqa: BLE001
                        dims = {}
                    bd = f"morning_dim:{list(dims.keys())[0]}" if dims else "全部"
                else:
                    bd = _board_of(db, ev.ts_code)
                if bd not in ("全部",) and not bd.startswith("morning_dim:"):
                    board_groups.setdefault(bd, []).append(ev)
            for bd, bitems in board_groups.items():
                updated += _write_skill(env, stype, f"board:{bd}", bitems, min_samples=MIN_SAMPLES)

        db.commit()
        logger.info("进化-提炼：%d 个技能分组", updated)
        return {"skills": updated}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("进化-提炼失败: %s", exc)
        return {"skills": 0, "error": str(exc)}
    finally:
        db.close()


def run_evolution() -> dict:
    """每日进化全流程：记录当日 → 回填到期 → 提炼技能。"""
    rec = record_daily_strategies()
    filled = backfill_evolution()
    refined = refine_skills()
    return {"recorded": rec, "backfilled": filled, "refined": refined}


def get_evolution_dashboard() -> dict:
    """进化仪表盘：技能库 + 最近记录统计。"""
    db = SessionLocal()
    try:
        skills = (
            db.query(EvolutionSkill)
            .order_by(EvolutionSkill.status.desc(), EvolutionSkill.sample_count.desc())
            .limit(50)
            .all()
        )
        total_records = db.query(StrategyEvolution).count()
        filled = db.query(StrategyEvolution).filter(StrategyEvolution.pct_3d.isnot(None)).count()
        recent = (
            db.query(StrategyEvolution.trade_date)
            .distinct()
            .order_by(StrategyEvolution.trade_date.desc())
            .limit(5)
        ).all()
        return {
            "skills": [
                {
                    "environment": s.environment,
                    "strategy_type": s.strategy_type,
                    "skill_name": s.skill_name,
                    "description": s.description,
                    "sample_count": s.sample_count,
                    "win_rate_3d": s.win_rate_3d,
                    "hit_rate_3d": s.hit_rate_3d,
                    "avg_3d": s.avg_3d,
                    "status": s.status,
                    "weight": s.weight,
                    "last_updated": s.last_updated,
                }
                for s in skills
            ],
            "total_records": total_records,
            "filled_records": filled,
            "recent_dates": [r[0] for r in recent],
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
        }
    finally:
        db.close()


def line_progress(db=None, min_samples: int = 20) -> list[dict]:
    """进化理想·三线达标进度（Q1，2026-09-01 老大拍板定稿）。

    短线/波段/长线各自的 胜率/盈亏比/E(R) 当前值与达标判定，
    达标线 = trading_style.LINE_TARGETS（分线取值：50/45/40 + 盈亏比>1.5 + E(R)>0）。

    口径：每条线按 TRADING_STYLES 策略集合汇总 strategy_evolution 已回填记录；
    各策略按自身周期窗口（eval_window.eval_field）取表现字段；
    胜率 = 字段 >0 占比；盈亏比 = 平均盈利/平均亏损；E(R) ≈ 字段均值。
    样本 < min_samples → insufficient（数据不足态，对齐豆包原型口径）。
    """
    from app.models.evolution import StrategyEvolution
    from app.services.trading_style import (
        TRADING_STYLES,
        eval_window,
        get_field_value,
        evaluate_line,
    )

    own = db is None
    if own:
        db = SessionLocal()
    try:
        out: list[dict] = []
        for line, meta in TRADING_STYLES.items():
            vals: list[float] = []
            for st in meta["strategies"]:
                field = eval_window(st)["eval_field"]
                rows = (
                    db.query(StrategyEvolution)
                    .filter(StrategyEvolution.strategy_type == st)
                    .all()
                )
                for r in rows:
                    v = get_field_value(r, field)
                    if v is not None:
                        vals.append(float(v))
            n = len(vals)
            targets = evaluate_line(line, None, None, None)
            if n < min_samples:
                out.append({
                    "line": line, "label": meta["label"], "n": n,
                    "insufficient": True,
                    "win_rate": None, "payoff": None, "avg_ret": None,
                    "passed": 0, "all_passed": False, "targets": targets,
                })
                continue
            wins = [v for v in vals if v > 0]
            losses = [abs(v) for v in vals if v <= 0]
            win_rate = len(wins) / n
            avg_win = sum(wins) / len(wins) if wins else 0.0
            avg_loss = sum(losses) / len(losses) if losses else 0.0
            payoff = (avg_win / avg_loss) if avg_loss > 0 else None
            avg_ret = sum(vals) / n
            ev = evaluate_line(line, win_rate * 100, payoff, avg_ret)
            out.append({
                "line": line, "label": meta["label"], "n": n,
                "insufficient": False,
                "win_rate": round(win_rate * 100, 1),
                "payoff": round(payoff, 2) if payoff is not None else None,
                "avg_ret": round(avg_ret, 2),
                "passed": ev["passed"], "all_passed": ev["all_passed"],
                "targets": ev,
            })
        return out
    finally:
        if own:
            db.close()
