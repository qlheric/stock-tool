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


def _board_dim_enabled() -> bool:
    """D1 Phase 4 板块维度开关（**默认关闭** · `20260926-1215` DSH 派单 §一.2）。

    关闭态 = 与改动前**逐字节等价**：`strategy_parameter` 里仍只出现 `board='全部'` 的行、
    选股侧下发结果与改动前完全一致（这是验收硬判据，不是修辞）。
    读取失败一律按**关闭**处置（宁可不激活）。
    """
    try:
        from app.core.config import settings

        return bool(getattr(settings, "phase4_board_params", False))
    except Exception:  # noqa: BLE001
        return False


def _ensure_table() -> None:
    """确保 strategy_parameter 表存在（create_all 幂等；服务与脚本共用）。"""
    try:
        from app.core.database import Base, engine

        from app.models.strategy_parameter import StrategyParameter  # noqa: F401

        Base.metadata.create_all(bind=engine)
    except Exception as exc:  # noqa: BLE001
        logger.warning("strategy_parameter 建表失败: %s", exc)


def get_strategy_params(strategy_id: str, board: str = "全部", environment: str = "全部") -> dict:
    """选股功能读取进化后的参数：strategy_type -> params dict（条件名 -> {参数: 值}）。

    **关闭态（默认）** ＝ 改动前的两级路径：`(board, stype)` → `("全部", stype)`，
    且**不筛 `environment`**（旧行为逐字节保留）。
    **开启态（Phase 4）** ＝ `briefs/b18_two_level_evolution.md` §3.2 四级回退链：
    `(env,board,stype)` → `(env,"全部",stype)` → `("全部",board,stype)` → `("全部","全部",stype)`
    → 无记录（返回空，调用方用内置默认值）。

    注：签名沿用既有 `(strategy_id, board)` 位置参数（派单 §一.1 文字写作 `(env, board, stype)`），
    `environment` 以**第三位关键字参数**追加，不破坏既有调用点。
    """
    if not strategy_id:
        return {}
    if _board_dim_enabled():
        chain: tuple = (
            (environment, board),
            (environment, "全部"),
            ("全部", board),
            ("全部", "全部"),
        )
    else:
        chain = ((None, board), (None, "全部"))  # None = 不筛 environment（旧行为）
    db = SessionLocal()
    try:
        for env_try, board_try in chain:
            conds = [
                StrategyParameter.board == board_try,
                StrategyParameter.strategy_type == strategy_id,
            ]
            if env_try is not None:
                conds.append(StrategyParameter.environment == env_try)
            row = db.execute(select(StrategyParameter).where(*conds)).scalar_one_or_none()
            if row is not None:
                try:
                    return json.loads(row.params or "{}")
                except Exception:  # noqa: BLE001
                    return {}
        return {}
    finally:
        db.close()


def _cond_params(strategy_type: str, board: str = "全部", environment: str = "全部") -> dict[str, dict]:
    """策略当前生效参数（进化结果 或 默认）。"""
    evolved = get_strategy_params(strategy_type, board, environment)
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


def _evaluate_params(day_data, pct3, dates, conds: list, params: dict,
                     allow: set | None = None) -> tuple[int, float, float, float]:
    """回放评估一组参数：遍历回放日×票池，命中条件股票的 pct_3d → (n, 胜率%, 达标率%, 均收益%)。

    Optuna 搜索与网格回退共用（口径与终极进化一致：3日胜率 + 达标率≥3%）。
    `allow=None` ⇒ 全市场（**旧行为**）；给定集合 ⇒ 只统计该票池（Phase 4 板块级）。
    """
    n = wins = hits = 0
    sum3 = 0.0
    for d in dates:
        dd = day_data[d]
        for ts, ind in dd["ind"].items():
            if allow is not None and ts not in allow:
                continue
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


def _prepare_replay(db, days: int):
    """回放数据准备（原 `evolve_parameters` 第 1/2/3 步，**逐字搬移**）。

    返回 `(dates, day_data, pct3)`；无历史指标数据时返回 `None`。
    两态共用同一份准备逻辑 ⇒ 「关闭态逐字节等价」不受影响。
    """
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
        return None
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

    return dates, day_data, pct3


def _label(environment: str, board: str, strategy_type: str) -> str:
    """日志／结果键用组名。关闭态（env/board 均 `全部`）返回裸 `strategy_type` ⇒ 旧输出逐字不变。"""
    if board == "全部" and environment == "全部":
        return strategy_type
    return f"{environment}|{board}|{strategy_type}"


def _ledger_row(environment: str, board: str, strategy_type: str, grid: dict,
                method: str, n_trials: int, *, in_sample: dict | None = None,
                holdout_tail: dict | None = None, changed: bool | None = None,
                note: str | None = None) -> dict:
    """台账逐组明细（派单 `20260926-2220` §一.A）。**纯组装**，不写盘、不影响搜索结果。"""
    row = {
        "group": _label(environment, board, strategy_type),
        "strategy_type": strategy_type,
        "environment": environment,
        "board": board,
        "method": method,
        "n_trials": n_trials,          # ← `N` 的来源；None 由台账侧显式拒收
        "grid": grid,
        "changed": changed,
    }
    if in_sample is not None:
        row["in_sample"] = in_sample
    if holdout_tail is not None:
        row["holdout_tail"] = holdout_tail
    if note:
        row["note"] = note
    return row


def _holdout_eval(day_data, pct3, dates, conds, params, allow) -> dict:
    """窗口尾部（样本外段）重算 —— 零样本时各指标写 `null`，**不写成 0 值**。

    ⚠ 与台账 `oos_caliber` 同一条自曝：本轮搜索用的是**全窗口** ⇒ 该值含内样本污染。
    """
    if not dates:
        return {"n": 0, "win_rate": None, "hit_rate": None, "avg3": None,
                "error": "样本外段为空（切分失败或窗口过短）"}
    try:
        n, wr, hr, avg3 = _evaluate_params(day_data, pct3, dates, conds, params, allow)
    except Exception as exc:  # noqa: BLE001
        # 台账是**只加不改**的旁路 ⇒ 它自己的读失败**不得**掀翻进化主流程；
        # 但也不静默：`error` 随数落进台账、日志同时留痕（缺读数必须可归因）。
        logger.warning("台账样本外段重算失败（不影响本轮进化）: %s", exc)
        return {"n": 0, "win_rate": None, "hit_rate": None, "avg3": None, "error": str(exc)}
    if not n:
        return {"n": 0, "win_rate": None, "hit_rate": None, "avg3": None}
    return {"n": n, "win_rate": wr, "hit_rate": hr, "avg3": avg3}


def _search_and_store(db, day_data, pct3, dates, min_samples: int, groups: list,
                      trial_log: list | None = None,
                      holdout_dates: list | None = None) -> dict:
    """按 `groups` 逐组搜索并落库（原第 4 步循环体，缩进与语义**逐字保留**）。

    `groups = [(environment, board, allow, strategy_type, grid), ...]`
      · **关闭态**：每组 `("全部", "全部", None, stype, grid)` ⇒ 与原行为逐字节等价；
      · **开启态**：每组 `(env, board, 该板块票池, stype, grid)`；`board == "未分类"` 的组
        在构造期已被剔除（无 board 映射的个股一律不落参数）。
    `allow=None` ⇒ 全市场（旧行为）；给定集合 ⇒ 只统计该票池。

    `trial_log` / `holdout_dates`（派单 `20260926-2220` §一.A，**默认 `None` ⇒ 原行为零变化**）：
    传入则逐组追加试验事实（含 `n_trials`）与样本外段重算 —— **只读、只记录**，
    不参与任何搜索决策、不改 `results` 结构、不落库。
    """
    # 4. 对每个策略：Optuna 贝叶斯优化搜索最优因子参数（2026-08-28 升级，
    #    替换 PARAM_GRID 穷举为 TPE；失败自动回退网格穷举——优化器只探索，不改回放/核验链路）
    from app.services.screener_service import STRATEGIES

    results: dict[str, dict] = {}
    for environment, board, allow, strategy_type, grid in groups:
        if not grid:
            continue
        sid = strategy_type.replace("screener_", "")
        strategy = STRATEGIES.get(sid)
        if not strategy:
            if trial_log is not None:
                trial_log.append(_ledger_row(
                    environment, board, strategy_type, grid, "skipped", 0,
                    changed=False, note="STRATEGIES 里无 sid=%s ⇒ 本组未执行搜索" % sid))
            continue
        conds = strategy["conditions"]
        base_params = _cond_params(strategy_type, board, environment)

        # ── 真样本外切分（派单 `20260926-2315` §二.1/§二.2）──────────────────────
        # **默认关**：`E3_TRUE_OOS_SPLIT` 未开 ⇒ `search_dates is dates`、
        # `oos_holdout is holdout_dates` ⇒ 与改动前**逐字节同行为**（不激活不改进化结果）。
        # 开启 ⇒ 本组搜索只用训练段（已按本策略所在线的 H 做 purge + embargo），
        # 台账 `holdout_tail` 语义变为**真样本外**。
        search_dates, oos_holdout = _oos_split_for(dates, strategy_type, holdout_dates)

        # 默认参数基线（对照）
        def_n, def_wr, def_hr, _ = _evaluate_params(day_data, pct3, search_dates, conds, base_params, allow)

        # Phase 4 宁缺毋滥：**组内样本不足 ⇒ 整组跳过**，不降门槛凑数（派单 §一.1）。
        # 关闭态 `allow is None` ⇒ 不进此分支，原行为不变。
        if allow is not None and (def_n or 0) < min_samples:
            logger.info("参数进化 %s：组内样本 %d < %d，整组跳过",
                        _label(environment, board, strategy_type), def_n or 0, min_samples)
            if trial_log is not None:
                trial_log.append(_ledger_row(
                    environment, board, strategy_type, grid, "skipped", 0,
                    in_sample={"n": def_n or 0, "win_rate": def_wr or 0.0,
                               "hit_rate": def_hr or 0.0, "avg3": 0.0},
                    changed=False, note="组内样本 %d < %d ⇒ 整组跳过（宁缺毋滥）" % (
                        def_n or 0, min_samples)))
            continue

        best = None  # (params, n, wr, hr, avg3, method)
        # 台账：本组**实际执行**的搜索评估次数（口径见 evolution_trial_ledger.N_CALIBER）
        trials_run = 0
        search_method = "optuna"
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
                n, wr, hr, _ = _evaluate_params(day_data, pct3, search_dates, conds, params, allow)
                if n < min_samples:
                    raise optuna.TrialPruned()  # 样本不足：剪枝（不浪费回放）
                # 目标口径与终极进化一致：3日胜率为主，达标率为辅（微小量防止并列）
                return -wr - hr / 1000.0

            study = optuna.create_study(direction="minimize")
            study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
            trials_run = len(study.trials)   # 台账 N：含被 TrialPruned 剪枝的试探
            bp = json.loads(json.dumps(base_params))
            for fullkey in grid:
                cond, _, pkey = fullkey.partition(".")
                name = f"{cond}.{pkey}"
                if name in study.best_params:
                    bp.setdefault(cond, {})[pkey] = study.best_params[name]
            best_n, best_wr, best_hr, best_avg = _evaluate_params(day_data, pct3, search_dates, conds, bp, allow)
            if best_n >= min_samples:
                best = (bp, best_n, best_wr, best_hr, best_avg, "optuna")
        except Exception as exc:  # noqa: BLE001
            logger.warning("参数进化 %s Optuna 搜索失败，回退网格穷举: %s", strategy_type, exc)
            search_method = "grid"
            # 回退：网格穷举（原逻辑，保证搜索失败不降级数据质量）
            variants: list[tuple[str, dict]] = [("default", base_params)]
            for fullkey, values in grid.items():
                cond, _, pkey = fullkey.partition(".")
                for v in values:
                    variants.append((f"{cond}.{pkey}={v}", _build_variant(base_params, cond, pkey, v)))
            best_win = -1.0
            best_hr_ref = -1.0
            for label, vparams in variants:
                n, wr, hr, avg3 = _evaluate_params(day_data, pct3, search_dates, conds, vparams, allow)
                if n >= min_samples and (wr > best_win or (wr == best_win and hr > best_hr_ref)):
                    best_win, best_hr_ref = wr, hr
                    best = (vparams, n, wr, hr, avg3, f"grid:{label}")
            trials_run = len(variants)   # 台账 N：网格回退 = 穷举的变体数（含 default 基线）

        # 宁缺毋滥：最优样本不足或用默认更优则不调整
        accepted = bool(best) and best[1] >= min_samples and (
            best[2] > def_wr or (best[2] == def_wr and best[3] > def_hr)
        )
        if accepted:
            _save_param(db, strategy_type, best[0], best[1], best[2], best[3], best[4],
                        board=board, environment=environment)
            results[_label(environment, board, strategy_type)] = {
                "from": base_params, "to": best[0],
                "sample": best[1], "win_rate_3d": best[2], "hit_rate_3d": best[3],
                "changed": True, "method": best[5],
            }
            logger.info("参数进化 %s：默认→最优（样本%d 胜率%.1f%% 达标%.1f%%，%s）",
                        _label(environment, board, strategy_type),
                        best[1], best[2], best[3], best[5])
        else:
            logger.info("参数进化 %s：默认参数仍最优或样本不足（样本%d 胜率%.1f%%），保持",
                        _label(environment, board, strategy_type), (def_n or 0), (def_wr or 0))

        # ── 试验台账（派单 20260926-2220 §一.A）：**只记录**本轮事实 ──────────────
        # 记录对象 = 「本轮最终生效的参数」（被采纳的最优 / 否则默认）在**同一组参数**下的
        # 内样本读数与窗口尾部读数 ⇒ 两个数可直接对照，正是「真本事 vs 试出来的运气」要的输入。
        if trial_log is not None:
            eff = best if accepted else None
            trial_log.append(_ledger_row(
                environment, board, strategy_type, grid, search_method, trials_run,
                in_sample={
                    "n": eff[1] if eff else (def_n or 0),
                    "win_rate": eff[2] if eff else (def_wr or 0.0),
                    "hit_rate": eff[3] if eff else (def_hr or 0.0),
                    "avg3": eff[4] if eff else 0.0,
                },
                holdout_tail=_holdout_eval(
                    day_data, pct3, oos_holdout or [],
                    conds, eff[0] if eff else base_params, allow),
                changed=accepted))
    return results


def _save_param(db, strategy_type: str, params: dict, n: int, wr: float, hr: float, avg3: float,
                board: str = "全部", environment: str = "全部") -> None:
    """落库最优参数（幂等 upsert；两级架构 = `(environment, board, strategy_type)` 三元组）。

    关闭态下 `board` / `environment` 恒为 `'全部'` ⇒ 落库内容与改动前逐字节一致。
    """
    now_s = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    round_no = (db.execute(select(func.max(StrategyParameter.updated_round))).scalar() or 0) + 1
    exist = db.execute(
        select(StrategyParameter).where(
            StrategyParameter.environment == environment,
            StrategyParameter.board == board,
            StrategyParameter.strategy_type == strategy_type,
        )
    ).scalar_one_or_none()
    data = {
        "params": json.dumps(params, ensure_ascii=False),
        "default_params": json.dumps(_cond_params(strategy_type, board, environment), ensure_ascii=False),
        "sample_count": n, "win_rate_3d": wr, "hit_rate_3d": hr, "avg_3d": avg3,
        "updated_round": round_no, "last_updated": now_s,
    }
    if exist:
        for k, v in data.items():
            setattr(exist, k, v)
    else:
        db.add(StrategyParameter(environment=environment, board=board,
                                 strategy_type=strategy_type, **data))


# =====================================================================================
# D1 Phase 4：按板块回放参数进化（`20260926-1215` DSH 派单 · **落地不激活**）
# 关闭态（`settings.phase4_board_params = False`，默认）走 `_evolve_by_strategy`：
# groups 每组 `("全部", "全部", None, stype, grid)` ⇒ 票池/参数/落库/结果键/日志全部退化原值。
# =====================================================================================

PHASE4_GATE_THRESHOLD = 30  # 激活门槛（DSH 2026-09-26 裁定：阈值恒 30，改需 DSH 复核）


def _board_pools(db, day_data, dates) -> dict[str, set]:
    """回放窗内出现过的票 → 按 `stock_board` 归板块（唯一入口 = `master_strategy_service._board_of`）。

    `未分类`（无 board 映射）**不进池** ⇒ 该组一律不落参数（派单 §四）。
    不另写映射、不依赖 `factors.industry` 自报值。
    """
    from app.services.master_strategy_service import _board_of

    bmap: dict[str, str] = {}
    for d in dates:
        for ts in day_data[d]["ind"]:
            if ts not in bmap:
                bmap[ts] = _board_of(db, ts)
    pools: dict[str, set] = {}
    for ts, bd in bmap.items():
        if not bd or bd == "未分类":
            continue
        pools.setdefault(bd, set()).add(ts)
    return pools


def _evolve_by_strategy(db, day_data, pct3, dates, min_samples: int,
                        trial_log: list | None = None,
                        holdout_dates: list | None = None) -> dict:
    """**关闭态路径**：按 `strategy_type` 全局搜参（改动前行为）。

    每组 `("全部", "全部", None, stype, grid)` ⇒ `_search_and_store` 内部全部退化为原值。
    `trial_log`/`holdout_dates` 仅透传给试验台账（默认 `None` ⇒ 行为不变）。
    """
    groups = [("全部", "全部", None, stype, grid) for stype, grid in PARAM_GRID.items()]
    return _search_and_store(db, day_data, pct3, dates, min_samples, groups,
                             trial_log=trial_log, holdout_dates=holdout_dates)


def _evolve_by_board(db, day_data, pct3, dates, min_samples: int,
                     environment: str | None,
                     trial_log: list | None = None,
                     holdout_dates: list | None = None) -> dict:
    """**开启态路径**：按 `(environment, board, strategy_type)` 分组**独立**搜参。

    - 「整组样本不足 ⇒ 跳过」由 `_search_and_store` 内的早退执行（`allow is not None` 分支）；
    - `board == "未分类"` 的组在 `_board_pools` 构造期已剔除；
    - `environment` 缺省取**当前**市场环境快照 —— 与 `strategy_evolution` 侧
      「记录时写入当时环境」同范式（不猜、不编）。
    """
    env = environment or ""
    if not env:
        try:
            from app.services.evolution_service import _snapshot_environment

            env = _snapshot_environment(db).get("environment") or "全部"
        except Exception as exc:  # noqa: BLE001
            logger.warning("Phase 4 环境快照失败，按「全部」处置: %s", exc)
            env = "全部"

    pools = _board_pools(db, day_data, dates)
    groups = [
        (env, board, allow, stype, grid)
        for board, allow in sorted(pools.items())
        for stype, grid in PARAM_GRID.items()
    ]
    logger.info("参数进化(Phase 4)：环境=%s 板块=%d 个 组=%d 个（策略 %d × 板块）",
                env, len(pools), len(groups), len(PARAM_GRID))
    return _search_and_store(db, day_data, pct3, dates, min_samples, groups,
                             trial_log=trial_log, holdout_dates=holdout_dates)


def phase4_gate_status(db) -> dict:
    """Phase 4 激活门槛读数（**只读** · 可直接复算）。

    口径（DSH `20260926-1215` §二，照做不改）：
      · **口径 B = 只统计 `PARAM_GRID` 里真正有参可调的策略** —— 无 `PARAM_GRID` 的策略
        没有参数可进化，算进门槛只会**造成假破**；口径 A（全部 `strategy_type`）仅作旁证并列打印。
      · 阈值**恒为 30**。
      · 达标判据用**行数**（`strategy_evolution` 行），**同时打印已回填数**
        （`pct_3d IS NOT NULL`）—— 两者并列，不许只报一个。
    """
    from app.models.evolution import StrategyEvolution

    rows = db.execute(
        select(StrategyEvolution.ts_code, StrategyEvolution.strategy_type, StrategyEvolution.pct_3d)
    ).fetchall()
    bmap: dict[str, str] = {}

    def bof(ts: str) -> str:
        if ts not in bmap:
            from app.services.master_strategy_service import _board_of

            bmap[ts] = _board_of(db, ts)
        return bmap[ts]

    out: dict = {"threshold": PHASE4_GATE_THRESHOLD, "calibers": {}}
    for label, only_grid in (("B_grid_strategies", True), ("A_all_strategy_types", False)):
        total: dict[tuple, int] = {}
        filled: dict[tuple, int] = {}
        for ts, st, p3 in rows:
            if only_grid and st not in PARAM_GRID:
                continue
            k = (bof(ts or ""), st)
            total[k] = total.get(k, 0) + 1
            if p3 is not None:
                filled[k] = filled.get(k, 0) + 1
        top = sorted(total.items(), key=lambda kv: -kv[1])[:5]
        out["calibers"][label] = {
            "groups": len(total),
            "rows": sum(total.values()),
            "max_rows": max(total.values()) if total else 0,
            "max_filled": max(filled.values()) if filled else 0,
            "ge_threshold": sum(1 for v in total.values() if v >= PHASE4_GATE_THRESHOLD),
            "top": [{"board": k[0], "strategy": k[1], "rows": v, "filled": filled.get(k, 0)}
                    for k, v in top],
        }
    out["gate_broken"] = out["calibers"]["B_grid_strategies"]["ge_threshold"] > 0
    return out


def _phase4_gate_check(db) -> None:
    """每轮进化后自检一次（**只读**）：破门槛 ⇒ `WARNING` 日志 ＋ 既有推送通道报 DSH。

    自检的一切异常均在此吞掉 —— **自检不得影响进化主流程**（宁可不报，不可办坏）。
    ⚠ 推送闸门的上线纪律（`AGENTS.md` v1.8.79 第 7 条：新告警先问适用域 ＋ 非交易日试跑一次）
    属**部署动作**，由 DSH 在真正激活前执行；本函数仅承载运行时行为。
    """
    try:
        st = phase4_gate_status(db)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Phase 4 门槛自检失败（不影响进化）: %s", exc)
        return
    b = st["calibers"]["B_grid_strategies"]
    a = st["calibers"]["A_all_strategy_types"]
    logger.info(
        "Phase 4 门槛自检（口径B/阈值%d）：组=%d 行=%d 最大组=%d(已回填%d) 达标组=%d"
        " ｜ 旁证口径A：最大组=%d 达标组=%d",
        st["threshold"], b["groups"], b["rows"], b["max_rows"], b["max_filled"],
        b["ge_threshold"], a["max_rows"], a["ge_threshold"],
    )
    if not st["gate_broken"]:
        return
    tbl = "\n".join(
        ["| 板块 | 策略 | 行数 | 已回填 |", "|:--|:--|--:|--:|"]
        + ["| %s | %s | %d | %d |" % (t["board"], t["strategy"], t["rows"], t["filled"])
           for t in b["top"]]
    )
    body = (
        "D1 Phase 4 激活门槛**已破**（口径 B = 仅 `PARAM_GRID` 内策略；阈值 %d）。\n\n"
        "达标组数 = %d ｜ 最大组行数 = %d（已回填 %d）\n\n%s\n\n"
        "⇒ 可考虑开启 `phase4_board_params=true`（`.env`）激活板块级参数进化。"
        % (st["threshold"], b["ge_threshold"], b["max_rows"], b["max_filled"], tbl)
    )
    logger.warning("Phase 4 门槛已破：达标组=%d 最大组行=%d(已回填%d)",
                   b["ge_threshold"], b["max_rows"], b["max_filled"])
    try:
        from app.services.push_service import content_dedup_suffix, push_message

        # 2026-10-02 派单 §A3：标题固定 + body 随读数变 ⇒ 按**内容哈希**分键（已剔时间戳），
        # 否则当天第二条「门槛状态变了」的呈报会被「同日+标题」误判重复而漏推。
        logger.warning("Phase 4 门槛呈报推送结果: %s",
                       push_message("【stock-tool】D1 Phase 4 激活门槛已破", body,
                                    dedup_suffix=content_dedup_suffix(body)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("Phase 4 门槛推送失败（不影响进化）: %s", exc)


def _holdout_dates(dates: list) -> list:
    """回放窗口尾部 30%（样本外段），口径复用 `backtest_framework.split_dates`（禁第二份复写）。

    ⚠ 只用于台账的**对照读数**：本轮搜索仍用全窗口 ⇒ 该段并非真样本外（见台账 `oos_caliber`）。
    """
    try:
        from app.services.backtest_framework import split_dates

        return split_dates(list(dates))[1]
    except Exception as exc:  # noqa: BLE001
        logger.warning("样本外段切分失败，台账该字段留空: %s", exc)
        return []


def _oos_split_for(dates: list, strategy_type: str, holdout_dates: list | None):
    """返回 **（本组搜索用日期, 台账样本外日期）**（派单 `20260926-2315` §二.1）。

    · **默认关**（`E3_TRUE_OOS_SPLIT` 未开）⇒ 原样返回 `(dates, holdout_dates)`，
      调用方行为**逐字节不变**；
    · **开启** ⇒ 搜索只用**训练段**（已按本策略所在线的 `H` 做 purge + embargo），
      样本外读数改用**测试段** ⇒ 台账 `holdout_tail` 成为真样本外；
    · 切分退化或异常 ⇒ 退回关闭态并 `logger.warning`（**失败要看得见**，不静默降级）。
    """
    try:
        from app.services.oos_split import purged_embargo_split, true_oos_split_enabled

        if not true_oos_split_enabled():
            return dates, holdout_dates
        sp = purged_embargo_split(list(dates), strategy_type=strategy_type)
        if not sp["train"] or not sp["test"]:
            logger.warning("真样本外切分退化（%s：train=%d test=%d）⇒ 本组退回全窗口",
                           strategy_type, len(sp["train"]), len(sp["test"]))
            return dates, holdout_dates
        logger.info("真样本外切分 %s：H=%d 训练=%d 测试=%d purge=%d embargo=%d",
                    strategy_type, sp["h"], len(sp["train"]), len(sp["test"]),
                    len(sp["purged"]), len(sp["embargoed"]))
        return sp["train"], sp["test"]
    except Exception as exc:  # noqa: BLE001
        logger.warning("真样本外切分失败，本组退回全窗口: %s", exc)
        return dates, holdout_dates


def _write_trial_ledger(dates: list, day_data: dict, trial_log: list) -> None:
    """把本轮试验事实落成机读台账（派单 `20260926-2220` §一.A）。

    **写失败必须显式报错**（`logger.error`，非 warning、非静默吞）—— 台账缺失意味着
    「本轮试了几组」再次不可复核，正是本件要治的病。台账**不参与**任何搜索决策、
    不改进化结果与权重，故写失败不影响本轮进化本身。
    """
    try:
        from app.services.evolution_trial_ledger import (
            OOS_CALIBER,
            TRUE_OOS_CALIBER,
            build_lines,
            build_round_entry,
            next_round_no,
            write_round,
        )
        from app.services.oos_split import true_oos_split_enabled

        # 口径随数落盘（派单 `20260926-2315` §二.1）：**未激活必须显式标「非真样本外」**，
        # 激活则改写为真样本外声明 —— 读数与它的口径永远同一批落盘，禁靠人事后回忆。
        caliber = TRUE_OOS_CALIBER if true_oos_split_enabled() else OOS_CALIBER
        from app.services.trading_style import STRATEGY_HORIZON

        def _line_of(st: str):
            """线归属必须**显式注册**（DSH `20260926-1905` 批复 §二.1）。
            本模块**不调** `horizon_of` —— 它对未注册名静默回退 `mid`，
            回退值不可当「归属」用；未注册 ⇒ 返回 `None`，由台账归入「未注册策略」桶。
            """
            if st in STRATEGY_HORIZON:
                return STRATEGY_HORIZON[st]
            prefixed = "watch_%s" % st          # 裸名归一（与 horizon_of 同规则，不另立口径）
            return STRATEGY_HORIZON.get(prefixed)

        sections = [d for d in dates if day_data.get(d, {}).get("ind")]
        entry = build_round_entry(
            round_no=next_round_no(),
            window={
                "start": dates[0] if dates else None,
                "end": dates[-1] if dates else None,
                "n_dates": len(dates),
                "n_sections": len(sections),
                "n_rows": sum(len(day_data[d]["ind"]) for d in sections),
            },
            grid=PARAM_GRID,
            groups=trial_log,
            lines=build_lines(trial_log, _line_of),
            oos_caliber=caliber,
        )
        path = write_round(entry)
        logger.info("进化试验台账已落盘：%s（N=%d · %d 组 · 窗口 %s~%s）",
                    path, entry["N"], entry["n_groups"],
                    entry["window"]["start"], entry["window"]["end"])
    except Exception as exc:  # noqa: BLE001
        logger.error("进化试验台账写入失败（本轮台账缺失，读数不可复核）: %s", exc)


def evolve_parameters(days: int = REPLAY_DAYS, min_samples: int = MIN_SAMPLES,
                      environment: str | None = None) -> dict:
    """终极进化：回放最近 days 个交易日，为每个有参数网格的策略搜索最优参数。

    返回：`{key: {"from": {...}, "to": {...}, "win_rate_3d": x, "sample": n, "changed": bool}}`
      · 关闭态（默认）`key = strategy_type` —— 与原返回结构**逐字一致**；
      · 开启态 `key = "{environment}|{board}|{strategy_type}"`。

    `environment` 仅开启态使用；`None` ⇒ 取当前市场环境快照（见 `_evolve_by_board`）。
    """
    _ensure_table()
    db = SessionLocal()
    try:
        prep = _prepare_replay(db, days)
        if prep is None:
            return {"error": "无历史指标数据"}
        dates, day_data, pct3 = prep

        # 试验台账旁路（派单 20260926-2220 §一.A）：只收集事实，不参与搜索决策
        trial_log: list = []
        holdout_dates = _holdout_dates(dates)

        if _board_dim_enabled():
            results = _evolve_by_board(db, day_data, pct3, dates, min_samples, environment,
                                       trial_log=trial_log, holdout_dates=holdout_dates)
        else:
            results = _evolve_by_strategy(db, day_data, pct3, dates, min_samples,
                                          trial_log=trial_log, holdout_dates=holdout_dates)

        _phase4_gate_check(db)  # 每轮进化后自检一次（只读；失败不影响本函数）
        db.commit()
        _write_trial_ledger(dates, day_data, trial_log)  # 落台账（失败显式报错，不回滚进化）
        return results
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("参数进化失败: %s", exc)
        return {"error": str(exc)}
    finally:
        db.close()
