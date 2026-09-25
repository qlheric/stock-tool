"""三线达标进度 v2（line_progress_v2）—— 2026-09-11 立（进化仪表盘 v2 契约）

在 v1（`evolution_service.line_progress`）基础上扩展，供前端「三线达标仪表盘 v2」消费。
返回结构（字段名不得改，前端 client.ts:501-543 已锁）：
  {
    "lines": [ {line, label, win_rate, payoff, er_gross, er_net, cost_impact,
                turnover_annual, annual_cost, net_annual_return, turnover_basis,
                avg_ret, insufficient, active_today, position_band,
                targets, targets_net, status, status_net} ],
    "env":    { current_state, samples, days_total, position_band, is_active_today,
                alert, alert_text, as_of },
    "env_matrix": [ {line, env_state, win_rate, er, samples, status} ]
  }

口径（2026-09-11 DSH 拍板，全部对齐前端契约）：

1. **单位口径（修 50× 成本错）**：`avg_ret/pct_*` 是**百分点**（1.29 = +1.29%），
   `DEFAULT_COST=0.002` 是**小数**（0.2%，双向合计）。故成本 = `DEFAULT_COST×100 = 0.2pp`，
   `er_net = er_gross − 0.2`。此前实现写成 `er_gross − DEFAULT_COST×2 = −0.004pp`，
   把成本少扣了 **50 倍**（0.004pp vs 0.2pp），并重复按"双向×2"再乘一次——
   已按 `exit_rules.DEFAULT_COST` 自带双向语义纠正（见其 docstring「双向成本」）。
2. **环境四态来源（修 env_matrix 全空）**：`StrategyEvolution.environment` 列**不是**四态词汇
   （实测只有 '牛' 620 / '震荡' 476 两种值），`emotion_phase` 是另一套词汇
   （冰点/回暖/退潮/震荡，且无"高潮"）。四态的唯一权威口径 = `regime_service.rolling_regime_series()`
   （涨停家数滚动分位 p25/p75 + 涨跌家数比，反前视）→ **按 trade_date 逐行 join 打标**，
   不再信任落库字段。
3. **env.samples = 交易日天数**（前端文案「环境样本 N 天」+ `<20 仅供参考` 判据），
   不是策略行数。
4. **仓位带格式 = "0~2"**（0-10 成，不带"成"字；前端会自行追加"，如 "0~2" → 显示 "0~2 成"）。
   带值由**矩阵实证**反推（见 `_band_from_positive_lines`）——环境闸门**绑定三线方向**，
   不用全局开关（今晚实证：冰点对短线/波段为正、对长线为负；高潮对三线全负）。
5. **换手/年化口径**：`DEFAULT_HOLD=5` 日持有、年 250 交易日 → 50 次往返/年；
   单边按每期全额换仓计 → `turnover_annual = 50×100 = 5000%`；
   `annual_cost = 50×0.2 = 10.0pp`；`net_annual_return = 50×er_net`（线性，不外推复利）。
   口径字符串随 `turnover_basis` 下发，前端可标注假设。
6. **达标判定口径（只认成本后）**：`targets/status` 保留 v1 裸收益语义（向后兼容）；
   `targets_net/status_net` 用 `er_net` 重算 = **权威判定**（老大 9-09 拍板、WB v2.4.3 同口径）。
   三线 E(R) 裸为正、成本后转负时必须显示"未达标"。
"""
from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.exit_rules import DEFAULT_COST, DEFAULT_HOLD

# 窗口覆盖自检告警出口（2026-09-12 立）：口径见 `line_progress_v2` step 3c
logger = get_logger("line_progress_v2", "calc")
from app.services.regime_service import (
    STATE_CLIMAX,
    STATE_EBB,
    STATE_ICE,
    STATE_RECOVER,
)
from app.services.trading_style import (
    CRITERIA_VERSION,
    TRADING_STYLES,
    eval_window,
    evaluate_line,
    get_field_value,
)

# 环境四态（固定顺序，供 env_matrix 3×4 展开）
ENV_STATES = (STATE_ICE, STATE_EBB, STATE_RECOVER, STATE_CLIMAX)

# 成本（百分点口径）：DEFAULT_COST=0.002 是小数且已含买卖双向 → ×100 = 0.2pp
COST_PP = DEFAULT_COST * 100.0
# 年换手/年化成本口径：5 日持有 → 50 次往返/年
ROUNDS_PER_YEAR = 250.0 / DEFAULT_HOLD
TURNOVER_BASIS = (
    f"hold={DEFAULT_HOLD}d×250 交易日 → {ROUNDS_PER_YEAR:.0f} 次往返/年；"
    f"每期全额换仓 → 年换手 {ROUNDS_PER_YEAR * 100:.0f}%；"
    f"年成本 {ROUNDS_PER_YEAR * COST_PP:.1f}pp（{DEFAULT_COST * 100:.1f}%/往返）"
)

# 环境态 → 仓位带兜底（矩阵样本不足时用；退潮 0~2 成为 §5.3 锁档）
FALLBACK_BAND = {
    STATE_ICE: "2~4",
    STATE_EBB: "0~2",
    STATE_RECOVER: "2~5",
    STATE_CLIMAX: "0~2",
}

# ── 口径来源标注（老大 2026-09-11 拍板「标明口径来源」）──
# 三线指标有**两套来源不同、不可混比**的口径，本夜曾被我混用（把实盘口径 35.6% 与回放锁档
# 口径 47.9% 放进同一张表，被 Claude Code 复现质疑后纠正）：
#   ① 实盘记录口径 = 本 API 下发的值，来自 `strategy_evolution`（生产每日选股落库 + 前向收益回填），
#      样本 = 已回填记录数（当前仅百来行、短线还混窗）→ 波动大，只作趋势参考；
#   ② 回放锁档口径 = 回放引擎在 kline 上重演（锁档参数：止损分线、H3/H5/H10、成本 0.2%），
#      样本数千笔，是"策略能力"的判据依据（如 strict 闸门短线 valid 47.9%/1.85/+1.130%）。
# 前端与战报必须**显式标注**用的是哪一套。
METRIC_SOURCE = (
    "实盘记录口径 · strategy_evolution（按线汇总：短线 pct_1d / 波段·长线 pct_5d；"
    "样本 = 已回填前向收益的记录数，仍在回填中）"
)
BACKTEST_SOURCE = (
    "回放锁档口径 · 回放引擎（锁档参数：成本 0.2% 双向、分线止损、H3/H5/H10；"
    "证据见 knowledge/decisions/2026-09-11-winrate-methodology.md）"
)


def _env_series() -> list[dict]:
    """历史环境序列（滚动分位、反前视）：_load_recent_stats() + rolling_regime_series()。

    2026-09-12 改（派单 `20260912-0845-claude-env-series-window-auto`）：窗口**自适应**。
    原写死 260 个交易日 ⇒ 有效覆盖仅 `260 − 59 = 201` 天（前 59 天 `min_periods=60`
    不足、`state=None` 被 `_env_by_date` 过滤）⇒ 策略数据跨度一旦 >200 天，
    旧行会**静默漏 join**（`unmatched` 只累加、不报错），env_matrix 结果悄悄失真。
    现改为：下界由 `MIN(strategy_evolution.trade_date)` 往前推 260 个交易日自动决定
    （见 `regime_service.adaptive_window_start`）。
    """
    from app.services.regime_service import (
        _load_recent_stats,
        adaptive_window_start,
        rolling_regime_series,
    )

    start = adaptive_window_start()
    stats = _load_recent_stats(start_date=start)
    return rolling_regime_series(stats)


def _env_by_date(series: list[dict]) -> dict[str, str]:
    """{交易日: 四态}（只收 state 非空的行；trade_date 统一取前 10 位）。"""
    return {
        str(r["trade_date"])[:10]: r["state"]
        for r in series
        if r.get("state")
    }


def _band_from_positive_lines(positive: int) -> str:
    """按"当前环境下正期望的线数"反推仓位带（环境闸门绑定三线方向）。"""
    return {3: "6~8", 2: "4~6", 1: "2~4", 0: "0~2"}.get(positive, "0~2")


def _line_metrics(vals: list[float]) -> tuple[float | None, float | None]:
    """胜率（百分数）/ E(R)（百分点均值）。空样本 → (None, None)。"""
    n = len(vals)
    if n == 0:
        return None, None
    wins = [v for v in vals if v > 0]
    return round(100.0 * len(wins) / n, 1), round(sum(vals) / n, 2)


def line_progress_v2(db: Session | None = None, min_samples: int = 20) -> dict:
    """三线达标进度 v2：lines + env + env_matrix。"""
    from app.models.evolution import StrategyEvolution
    from app.services.evolution_service import line_progress

    own = db is None
    if own:
        db = SessionLocal()
    try:
        # ── 1. 三线（复用 v1 口径，加成本落差 / 换手年化 / status / active_today 占位）──
        base = line_progress(db=db, min_samples=min_samples)
        lines: list[dict] = []
        for row in base:
            er_gross = row["avg_ret"]
            er_net = round(er_gross - COST_PP, 2) if er_gross is not None else None
            cost_impact = round(-COST_PP, 2) if er_gross is not None else None
            status = (
                "insufficient" if row["insufficient"]
                else ("pass" if row["all_passed"] else "fail")
            )
            # 成本后达标判定（老大 9-09 拍板 / WB v2.4.3 同口径「达标判定只认成本后」）：
            # `targets`/`status` 沿用 v1 裸收益口径（向后兼容，勿改语义）；
            # `targets_net`/`status_net` 才是**权威判定**，前端达标徽章应读这两个。
            targets_net = evaluate_line(row["line"], row["win_rate"], row["payoff"], er_net)
            status_net = (
                "insufficient" if row["insufficient"]
                else ("pass" if targets_net["all_passed"] else "fail")
            )
            lines.append({
                "line": row["line"],
                "label": row["label"],
                "win_rate": row["win_rate"],
                "payoff": row["payoff"],
                "er_gross": er_gross,
                "er_net": er_net,
                "cost_impact": cost_impact,
                "turnover_annual": round(ROUNDS_PER_YEAR * 100, 1),
                "annual_cost": round(ROUNDS_PER_YEAR * COST_PP, 2),
                "net_annual_return": (
                    round(ROUNDS_PER_YEAR * er_net, 2) if er_net is not None else None
                ),
                "turnover_basis": TURNOVER_BASIS,
                "avg_ret": row["avg_ret"],
                "insufficient": row["insufficient"],
                # active_today / position_band 由矩阵回填（第 3 步）
                "active_today": None,
                "position_band": None,
                "targets": row["targets"],
                "targets_net": targets_net,
                "status": status,
                "status_net": status_net,
                # 口径来源（前端必须显示，防与回放锁档口径混比）
                "metric_source": METRIC_SOURCE,
            })

        # ── 2. 当前环境（序列最后一日；samples = 该态累计交易日天数）──
        series = _env_series()
        by_date = _env_by_date(series)
        last = series[-1] if series else {}
        current_state = last.get("state")
        samples = sum(1 for r in series if r.get("state") == current_state) if current_state else 0
        as_of = str(last.get("trade_date"))[:10] if last else None

        # ── 3. env_matrix（3 线 × 4 态）：按 trade_date join 权威四态，落库 environment 不可信 ──
        env_matrix: list[dict] = []
        line_hits: dict[str, dict] = {}
        for line, meta in TRADING_STYLES.items():
            buckets: dict[str, list[float]] = {st: [] for st in ENV_STATES}
            rows = (
                db.query(StrategyEvolution)
                .filter(StrategyEvolution.strategy_type.in_(meta["strategies"]))
                .all()
            )
            unmatched = 0
            for r in rows:
                st = by_date.get(str(r.trade_date)[:10])
                if not st:
                    unmatched += 1
                    continue
                field = eval_window(r.strategy_type)["eval_field"]
                v = get_field_value(r, field)
                if v is not None:
                    buckets.setdefault(st, []).append(float(v))
            line_hits[line] = {"unmatched": unmatched, "cells": {}}
            for st in ENV_STATES:
                vals = buckets.get(st, [])
                n = len(vals)
                if n < min_samples:
                    env_matrix.append({
                        "line": line, "env_state": st,
                        "win_rate": None, "er": None,
                        "samples": n, "status": "env-insufficient",
                    })
                    line_hits[line]["cells"][st] = None
                else:
                    wr, er = _line_metrics(vals)
                    env_matrix.append({
                        "line": line, "env_state": st,
                        "win_rate": wr, "er": er,
                        "samples": n, "status": "ok",
                    })
                    line_hits[line]["cells"][st] = er

        # ── 3c. 窗口覆盖自检（2026-09-12 立 · 派单 20260912-0845 要求「不再静默」）──
        # 原病灶：窗口写死 260 天，策略旧行 join 不上时 `unmatched` 只累加、**不报错**，
        # env_matrix 静默失真（"静默失真"类，最毒）。自检口径：窗口下界必须
        # <= 策略数据最早日；不覆盖 → **显式告警**（logger + 下发字段双通道）。
        window_start = str(series[0]["trade_date"])[:10] if series else None
        unmatched_total = sum(v["unmatched"] for v in line_hits.values())
        min_strategy_date = db.query(func.min(StrategyEvolution.trade_date)).scalar()
        min_strategy_date = str(min_strategy_date)[:10] if min_strategy_date else None
        coverage_ok = (
            min_strategy_date is None
            or (window_start is not None and window_start <= min_strategy_date)
        )
        if not coverage_ok:
            logger.warning(
                "env_matrix 窗口未覆盖全历史：window_start=%s > "
                "min(strategy_evolution.trade_date)=%s，%s 行策略数据 join 不上（结果失真）",
                window_start, min_strategy_date, unmatched_total,
            )

        # ── 3b. 环境闸门绑定三线：当前态各线 E(R)>0 → 该线今日可出手 ──
        for item in lines:
            cell = line_hits.get(item["line"], {}).get("cells", {}).get(current_state)
            item["active_today"] = bool(cell is not None and cell > 0)
            # 单线仓位带 = 该线自己的额度（正期望 → 2~4 成；否则 0~2 成）；
            # 全局仓位带（env.position_band）才按"正期望线数"汇总（下段计算）——
            # 不能用循环里的累计计数（顺序相关，2026-09-11 自检抓到）
            item["position_band"] = "2~4" if item["active_today"] else "0~2"
        active_lines = sum(1 for item in lines if item["active_today"])

        is_active_today = active_lines > 0
        if current_state is None:
            band = "0~2"
        elif env_matrix and all(
            c["status"] == "env-insufficient" for c in env_matrix
        ):
            band = FALLBACK_BAND.get(current_state, "0~2")   # 矩阵样本不足 → 兜底口径
        else:
            band = _band_from_positive_lines(active_lines)

        alert = current_state == STATE_EBB and is_active_today
        alert_text = (
            f"当前{current_state}期，仓位参考 {band} 成；系统在弱势环境仍有 {active_lines} 条线出手"
            "——环境错配是最大亏损源，建议人工复核"
            if alert else ""
        )
        env = {
            "current_state": current_state,
            "samples": samples,
            "days_total": len(series),
            "position_band": band,
            "is_active_today": is_active_today,
            "alert": alert,
            "alert_text": alert_text,
            "as_of": as_of,
            "matrix_source": "regime_service.rolling_regime_series + StrategyEvolution(trade_date join)",
            # ── 窗口覆盖自检（2026-09-12 新增字段，不改既有字段语义）──
            # 前端/战报可据此显示"环境矩阵是否覆盖全部策略历史"，防静默失真被当成正常。
            "window_start": window_start,
            "window_days": len(series),
            "unmatched_total": unmatched_total,
            "coverage_ok": coverage_ok,
            "coverage_note": (
                "窗口覆盖全历史（window_start ≤ min(strategy_evolution.trade_date)）"
                if coverage_ok else
                f"⚠️ 窗口未覆盖全历史：{window_start} > {min_strategy_date}，"
                f"{unmatched_total} 行策略未参与 env_matrix（结果失真）"
            ),
        }

        return {"lines": lines, "env": env, "env_matrix": env_matrix,
                "sources": {
                    "metrics": METRIC_SOURCE,
                    "backtest": BACKTEST_SOURCE,
                    "criteria_version": CRITERIA_VERSION,
                    "criteria_note": "判据 v2（老大 2026-09-11 拍板）：短线取消胜率门槛、改绑 strict 闸门；"
                                     "波段/长线维持胜率+盈亏比+E(R) 三条件。渲染请用 conditions_total，勿硬编码 /3。",
                    "as_of": as_of,
                }}
    finally:
        if own:
            db.close()
