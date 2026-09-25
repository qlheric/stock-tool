"""因子参数终极进化引擎：基于已发生数据回放，为每个选股策略网格搜索最优因子参数。

终极进化闭环（一切为胜率达标）：
选股（用当前参数）→ 落库 → 回填 1/3/5 日实际表现 → 【本引擎】对历史交易日回放
（不同参数组合在该日命中哪些股票 + 这些股票后续 3 日实际表现）→ 提炼"当前环境下
胜率/达标率最高的参数组合" → 落库 strategy_parameter → 下发选股功能读取 →
下一轮选股用进化后的参数。与权重进化（strategy_skill_weight）联动：权重调策略，
参数调因子——双通道共同逼近胜率达标。

宁缺毋滥：验证样本不足（< MIN_SAMPLES）时保持默认参数，不冒险调整。
"""
import datetime as dt
import json

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.indicator import IndicatorDaily
from app.models.kline import KlineDaily
from app.models.stock import StockBasic
from app.models.strategy_parameter import StrategyParameter
from app.services.forward_return import cum_return_pct, day_ratio

logger = get_logger("param_evol", "calc")

MIN_SAMPLES = 10          # 参数验证最小样本（宁缺毋滥：不足不调整）
HIT_3D_THRESHOLD = 3.0    # 达标：3日≥3%
REPLAY_DAYS = 10          # 回放最近多少个交易日（有指标数据的）

# Optuna 贝叶斯优化（2026-08-28 升级，替换 PARAM_GRID 穷举）：试验数受样本约束（宁缺毋滥）
N_TRIALS_MIN = 10
N_TRIALS_MAX = 40

# 每个策略的默认参数（与现有选股逻辑一致）与可调参数网格
# 键 = "条件名.参数名"，值 = 候选值列表（仅支持"单日指标可判"条件：rsi/量比/回踩/波动/KDJ/均线）
PARAM_GRID: dict[str, dict[str, list]] = {
    "screener_oversold_bounce": {
        "rsi_oversold.threshold": [20, 25, 30, 35],
    },
    "screener_bottom_reversal": {
        "rsi_oversold.threshold": [20, 25, 30],
    },
    "screener_pullback": {
        "pullback_ma20.dist": [0.02, 0.03, 0.05],
    },
    "screener_momentum_mid": {
        "volatility_low.max_vol": [2.5, 3.0, 3.5],
    },
}

# 条件 → 参数默认值（与 eval_condition 默认一致）
_COND_DEFAULTS: dict[str, dict[str, float]] = {
    "rsi_oversold": {"threshold": 30},
    "volume_surge": {"ratio": 2.0},
    "breakout_60d": {"days": 60},
    "breakout_20d": {"days": 20},
    "volume_shrink": {"ratio": 0.8},
    "pullback_ma20": {"dist": 0.03},
    "volatility_low": {"max_vol": 3.5},
}


def _ensure_table() -> None:
    """确保 strategy_parameter 表存在（create_all 幂等；服务与脚本共用）。"""
    try:
        from app.core.database import Base, engine

        from app.models.strategy_parameter import StrategyParameter  # noqa: F401

        Base.metadata.create_all(bind=engine)
    except Exception as exc:  # noqa: BLE001
        logger.warning("strategy_parameter 建表失败: %s", exc)


def get_strategy_params(strategy_id: str, board: str = "全部") -> dict:
    """选股功能读取进化后的参数：strategy_type -> params dict（条件名 -> {参数: 值}）。

    两级架构（2026-08-28）：先读板块级（board），无则回退 L2 总参数（'全部'）。
    无进化记录时返回空（调用方用默认参数）。
    """
    if not strategy_id:
        return {}
    db = SessionLocal()
    try:
        for bd in (board, "全部"):
            row = db.execute(
                select(StrategyParameter).where(
                    StrategyParameter.board == bd,
                    StrategyParameter.strategy_type == strategy_id,
                )
            ).scalar_one_or_none()
            if row is not None:
                try:
                    return json.loads(row.params or "{}")
                except Exception:  # noqa: BLE001
                    return {}
        return {}
    finally:
        db.close()


def _cond_params(strategy_type: str) -> dict[str, dict]:
    """策略当前生效参数（进化结果 或 默认）。"""
    evolved = get_strategy_params(strategy_type)
    out: dict[str, dict] = {}
    for cond, defaults in _COND_DEFAULTS.items():
        out[cond] = dict(defaults)
        ev = evolved.get(cond) or {}
        if isinstance(ev, dict):
            out[cond].update(ev)
    return out


def _build_variant(base: dict[str, dict], cond: str, key: str, value) -> dict[str, dict]:
    """在基础参数上替换 条件.参数 = 值，生成一个参数变体。"""
    import copy

    v = copy.deepcopy(base)
    v.setdefault(cond, {})[key] = value
    return v


def _eval_cond(cond: str, ind, kline, params: dict[str, dict]) -> bool:
    """轻量条件评估（复用 eval_condition 的语义，但只对单日指标行判断）。"""
    if ind is None:
        return False
    p = (params or {}).get(cond) or {}
    if cond == "rsi_oversold":
        return ind.rsi14 is not None and ind.rsi14 < float(p.get("threshold", 30))
    if cond == "volume_surge":
        return ind.vol_ratio is not None and ind.vol_ratio >= float(p.get("ratio", 2.0))
    if cond == "volume_shrink":
        return ind.vol_ratio is not None and 0 < ind.vol_ratio <= float(p.get("ratio", 0.8))
    if cond == "pullback_ma20":
        if not ind.ma20 or kline is None or not kline.get("close"):
            return False
        dist = abs(kline["close"] - ind.ma20) / ind.ma20
        return bool(dist <= float(p.get("dist", 0.03)) and kline["close"] >= ind.ma20 * 0.97)
    if cond == "volatility_low":
        return kline is not None and kline.get("vol20") is not None and kline["vol20"] < float(p.get("max_vol", 3.5))
    if cond == "kdj_golden_cross":
        return bool(ind.kdj_k is not None and ind.kdj_d is not None and ind.kdj_k > ind.kdj_d)
    if cond == "ma_bullish":
        return bool(
            ind.ma5 and ind.ma10 and ind.ma20 and ind.ma60
            and ind.ma5 > ind.ma10 > ind.ma20 > ind.ma60
        )
    if cond == "price_above_ma20":
        return bool(ind.ma20 and kline is not None and kline.get("close") and kline["close"] > ind.ma20)
    return False


def _evaluate_params(day_data, pct3, dates, conds: list, params: dict) -> tuple[int, float, float, float]:
    """回放评估一组参数：遍历回放日×全市场，命中条件股票的 pct_3d → (n, 胜率%, 达标率%, 均收益%)。

    Optuna 搜索与网格回退共用（口径与终极进化一致：3日胜率 + 达标率≥3%）。
    """
    n = wins = hits = 0
    sum3 = 0.0
    for d in dates:
        dd = day_data[d]
        for ts, ind in dd["ind"].items():
            kctx = dd["kctx"].get(ts)
            ok = True
            for c in conds:
                if not _eval_cond(c, ind, kctx, params):
                    ok = False
                    break
            if ok:
                p = pct3.get(d, {}).get(ts)
                if p is None:
                    continue
                n += 1
                sum3 += p
                if p > 0:
                    wins += 1
                if p >= HIT_3D_THRESHOLD:
                    hits += 1
    wr = round(wins / n * 100, 1) if n else 0.0
    hr = round(hits / n * 100, 1) if n else 0.0
    avg3 = round(sum3 / n, 2) if n else 0.0
    return n, wr, hr, avg3


def evolve_parameters(days: int = REPLAY_DAYS, min_samples: int = MIN_SAMPLES) -> dict:
    """终极进化：回放最近 days 个交易日，为每个有参数网格的策略搜索最优参数。

    返回：{strategy_type: {"from": {...}, "to": {...}, "win_rate_3d": x, "sample": n, "changed": bool}}
    """
    _ensure_table()
    db = SessionLocal()
    try:
        # 1. 取最近 days 个有指标数据的交易日（升序）
        dates = [
            r[0]
            for r in db.execute(
                select(IndicatorDaily.trade_date)
                .distinct()
                .order_by(IndicatorDaily.trade_date.desc())
                .limit(days)
            ).fetchall()
        ]
        dates = list(reversed(dates))
        if not dates:
            return {"error": "无历史指标数据"}
        logger.info("参数进化：回放 %d 个交易日 %s ~ %s", len(dates), dates[0], dates[-1])

        # 2. 对每个交易日：加载当日全市场指标 + K 线（收盘/突破天数/20日波动）
        day_data: dict[str, dict] = {}  # date -> {ts_code: (indicator_row, kline_ctx)}
        for d in dates:
            inds = db.execute(
                select(IndicatorDaily).where(IndicatorDaily.trade_date == d)
            ).scalars().all()
            kl = db.execute(
                select(KlineDaily).where(KlineDaily.trade_date == d)
            ).scalars().all()
            kctx: dict[str, dict] = {}
            for k in kl:
                if k.close is None:
                    continue
                # 突破天数：当日 close 高于过去 N 日的最高价（用当前指标表无法回溯，用 K 线近似）
                kctx[k.ts_code] = {"close": k.close}
            ind_map: dict[str, object] = {i.ts_code: i for i in inds}
            day_data[d] = {"ind": ind_map, "kctx": kctx}
            logger.info("参数进化：%s 指标 %d 只", d, len(ind_map))

        # 3. 计算每只股票在 D 日后第 3 个交易日的 pct_3d（用于胜率评估）
        pct3: dict[str, dict[str, float | None]] = {}
        for i, d in enumerate(dates):
            d_pct = {}
            fwd = dates[i + 3] if i + 3 < len(dates) else None
            if fwd:
                # 3 日累计涨幅一律走「日收益累乘」（派单 20260925-1746 §二）：
                # 原 `fwd_close/close - 1` 是**跨除权日端点比值**，而本值是 Optuna 目标
                # 函数的胜率输入 ⇒ 学错的参数会**下发到选股**。
                # 窗口 = (d, fwd] 各日日收益；任一日 `pct_chg` 与 `close/pre_close` 双缺
                # ⇒ 日收益为 None ⇒ 该票本日不作数（不把 NULL 当 0%，也不猜）。
                span_rows = (
                    db.execute(
                        select(KlineDaily)
                        .where(KlineDaily.trade_date > d, KlineDaily.trade_date <= fwd)
                        .order_by(KlineDaily.trade_date.asc())
                    )
                    .scalars()
                    .all()
                )
                seq: dict[str, list] = {}
                for k in span_rows:
                    seq.setdefault(k.ts_code, []).append(k)
                for ts_code, seq_rows in seq.items():
                    if len(seq_rows) != 3:  # 窗口不齐（停牌/缺行）⇒ 不作数
                        continue
                    v = cum_return_pct([day_ratio(x) for x in seq_rows])
                    if v is not None:
                        d_pct[ts_code] = v
            pct3[d] = d_pct

        # 4. 对每个策略：Optuna 贝叶斯优化搜索最优因子参数（2026-08-28 升级，
        #    替换 PARAM_GRID 穷举为 TPE；失败自动回退网格穷举——优化器只探索，不改回放/核验链路）
        from app.services.screener_service import STRATEGIES

        results: dict[str, dict] = {}
        for strategy_type, grid in PARAM_GRID.items():
            if not grid:
                continue
            sid = strategy_type.replace("screener_", "")
            strategy = STRATEGIES.get(sid)
            if not strategy:
                continue
            conds = strategy["conditions"]
            base_params = _cond_params(strategy_type)

            # 默认参数基线（对照）
            def_n, def_wr, def_hr, _ = _evaluate_params(day_data, pct3, dates, conds, base_params)

            best = None  # (params, n, wr, hr, avg3, method)
            try:
                import optuna

                # 试验数受样本约束（宁缺毋滥 + 避免浪费回放）
                n_trials = min(N_TRIALS_MAX, max(N_TRIALS_MIN, (def_n or 10) // 3))

                def objective(trial: "optuna.Trial") -> float:
                    params = json.loads(json.dumps(base_params))  # 深拷贝
                    for fullkey, values in grid.items():
                        cond, _, pkey = fullkey.partition(".")
                        if not values:
                            continue
                        name = f"{cond}.{pkey}"
                        vals = list(values)
                        if all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
                            params.setdefault(cond, {})[pkey] = trial.suggest_int(name, min(vals), max(vals))
                        elif all(isinstance(v, float) for v in vals):
                            params.setdefault(cond, {})[pkey] = trial.suggest_float(name, min(vals), max(vals))
                        else:
                            params.setdefault(cond, {})[pkey] = trial.suggest_categorical(name, vals)
                    n, wr, hr, _ = _evaluate_params(day_data, pct3, dates, conds, params)
                    if n < min_samples:
                        raise optuna.TrialPruned()  # 样本不足：剪枝（不浪费回放）
                    # 目标口径与终极进化一致：3日胜率为主，达标率为辅（微小量防止并列）
                    return -wr - hr / 1000.0

                study = optuna.create_study(direction="minimize")
                study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
                bp = json.loads(json.dumps(base_params))
                for fullkey in grid:
                    cond, _, pkey = fullkey.partition(".")
                    name = f"{cond}.{pkey}"
                    if name in study.best_params:
                        bp.setdefault(cond, {})[pkey] = study.best_params[name]
                best_n, best_wr, best_hr, best_avg = _evaluate_params(day_data, pct3, dates, conds, bp)
                if best_n >= min_samples:
                    best = (bp, best_n, best_wr, best_hr, best_avg, "optuna")
            except Exception as exc:  # noqa: BLE001
                logger.warning("参数进化 %s Optuna 搜索失败，回退网格穷举: %s", strategy_type, exc)
                # 回退：网格穷举（原逻辑，保证搜索失败不降级数据质量）
                variants: list[tuple[str, dict]] = [("default", base_params)]
                for fullkey, values in grid.items():
                    cond, _, pkey = fullkey.partition(".")
                    for v in values:
                        variants.append((f"{cond}.{pkey}={v}", _build_variant(base_params, cond, pkey, v)))
                best_win = -1.0
                best_hr_ref = -1.0
                for label, vparams in variants:
                    n, wr, hr, avg3 = _evaluate_params(day_data, pct3, dates, conds, vparams)
                    if n >= min_samples and (wr > best_win or (wr == best_win and hr > best_hr_ref)):
                        best_win, best_hr_ref = wr, hr
                        best = (vparams, n, wr, hr, avg3, f"grid:{label}")

            # 宁缺毋滥：最优样本不足或用默认更优则不调整
            if best and best[1] >= min_samples and (
                best[2] > def_wr or (best[2] == def_wr and best[3] > def_hr)
            ):
                _save_param(db, strategy_type, best[0], best[1], best[2], best[3], best[4])
                results[strategy_type] = {
                    "from": base_params, "to": best[0],
                    "sample": best[1], "win_rate_3d": best[2], "hit_rate_3d": best[3],
                    "changed": True, "method": best[5],
                }
                logger.info("参数进化 %s：默认→最优（样本%d 胜率%.1f%% 达标%.1f%%，%s）",
                            strategy_type, best[1], best[2], best[3], best[5])
            else:
                logger.info("参数进化 %s：默认参数仍最优或样本不足（样本%d 胜率%.1f%%），保持",
                            strategy_type, (def_n or 0), (def_wr or 0))
        db.commit()
        return results
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("参数进化失败: %s", exc)
        return {"error": str(exc)}
    finally:
        db.close()


def _save_param(db, strategy_type: str, params: dict, n: int, wr: float, hr: float, avg3: float,
                board: str = "全部") -> None:
    """落库最优参数（幂等 upsert；两级架构 board 维度）。"""
    from app.core.config import settings

    now_s = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    round_no = (db.execute(select(func.max(StrategyParameter.updated_round))).scalar() or 0) + 1
    exist = db.execute(
        select(StrategyParameter).where(
            StrategyParameter.board == board,
            StrategyParameter.strategy_type == strategy_type,
        )
    ).scalar_one_or_none()
    data = {
        "params": json.dumps(params, ensure_ascii=False),
        "default_params": json.dumps(_cond_params(strategy_type), ensure_ascii=False),
        "sample_count": n, "win_rate_3d": wr, "hit_rate_3d": hr, "avg_3d": avg3,
        "updated_round": round_no, "last_updated": now_s,
    }
    if exist:
        for k, v in data.items():
            setattr(exist, k, v)
    else:
        db.add(StrategyParameter(environment="全部", strategy_type=strategy_type, **data))
