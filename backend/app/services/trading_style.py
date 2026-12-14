"""炒股类型与策略周期体系：短线 / 波段 / 长线 各自评估与进化。

核心原则：策略因子所选股票对应不同持仓周期，进化评估窗口必须与之匹配——
- 短线策略（1-5 日）用 1/3 日表现评估（3 日达标线）
- 波段策略（10-60 日）用 3/5 日表现评估（5 日达标线稍宽）
- 长线策略（1-3 月+）用 5 日表现评估（5 日达标线更高，避免 3 日噪声误判）
当前实现统一用 pct_3d 评估所有策略，长线策略的 3 日波动不代表其真实能力，
会被误判强化/淘汰。本模块提供周期元数据与炒股类型组合，供进化与展示使用。
"""
import logging

logger = logging.getLogger(__name__)

# 2026-11-28 P1-a：常量与纯函数已下沉到 contracts（打断循环依赖）。
# 这里 re-export 保持 `from app.services.trading_style import X` 全部照旧可用（对外接口零变化）。
from app.services.contracts.trading_contracts import (  # noqa: F401
    CRITERIA_VERSION,
    ER_TARGET,
    EVOLUTION_TARGETS,
    HORIZON_META,
    LINE_TARGETS,
    STRATEGY_HORIZON,
    TRADING_STYLES,
    eval_window,
    horizon_of,
    line_target,
)

def get_field_value(record, field: str):
    """从记录取 pct_1d/3d/5d 字段值（字段不存在返回 None）。"""
    if not hasattr(record, field):
        return None
    return getattr(record, field)



def evaluate_line(line: str, win_rate: float | None, payoff: float | None,
                  avg_ret: float | None) -> dict:
    """按三线达标口径（v2）评估一项：胜率* / 盈亏比 / E(R)。

    win_rate/payoff 可传小数（0~1）或百分数（>1 视为百分数）；avg_ret 传百分数（>0 即 E(R)>0）。
    None 值按未达标处理（宁缺毋滥）。

    **v2 关键语义**：`win_rate_target is None` 的线（当前 = 短线）**不设胜率门槛** ——
    胜率项返回 `None` 并被**排除在条件总数之外**（`conditions_total` = 2），
    下游一律用 `passed/conditions_total` 渲染，`win_rate_required=False` 可作 UI 文案依据。
    """
    t = line_target(line)
    wr_required = t.get("win_rate_target") is not None

    def _frac(v: float | None) -> float | None:
        # 仅胜率用：>1 视为百分数（58 → 0.58）
        return (v / 100.0) if (v is not None and v > 1.0) else v

    wr = _frac(win_rate)
    pf = payoff  # 盈亏比是比值口径（1.31 = 赚1.31亏1），不做百分数换算
    win_rate_ok = (wr is not None and wr >= t["win_rate_target"]) if wr_required else None
    payoff_ok = pf is not None and pf > t["payoff_target"]
    er_ok = avg_ret is not None and avg_ret > ER_TARGET
    conds = [c for c in (win_rate_ok, payoff_ok, er_ok) if c is not None]
    passed = sum(1 for c in conds if c)
    total = len(conds)
    return {
        "line": line,
        "criteria_version": CRITERIA_VERSION,
        "criteria": t.get("criteria"),
        "gate": t.get("gate"),
        "win_rate_required": wr_required,
        "win_rate_target": (round(t["win_rate_target"] * 100, 1) if wr_required else None),
        "payoff_target": t["payoff_target"],
        "er_target": ER_TARGET,
        "win_rate_ok": win_rate_ok,
        "payoff_ok": payoff_ok,
        "er_ok": er_ok,
        "passed": passed,
        "conditions_total": total,
        "all_passed": total > 0 and passed == total,
    }
