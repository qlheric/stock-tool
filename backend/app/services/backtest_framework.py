# -*- coding: utf-8 -*-
"""回测框架 v1（任务12②，2026-09-01）：时间序列样本外切分 + 三线评估 + markdown 报告。

防过拟合底线：参数只在训练段调，测试段只评不调。本模块只做「评估 + 报告」，
参数调优由 strategy_evolve_params 在训练段单独跑，测试段用固定参数只评。
"""
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.replay import StrategyEvolutionReplay
from app.services.trading_style import eval_window, horizon_of

logger = get_logger("backtest", "calc")


def split_dates(dates: list[str], test_ratio: float = 0.3) -> tuple[list[str], list[str]]:
    """按时间顺序切分：后 test_ratio 为测试段，前段为训练段（时序样本外，不泄漏）。"""
    if not dates:
        return [], []
    n_test = max(1, int(round(len(dates) * test_ratio)))
    return list(dates[:-n_test]), list(dates[-n_test:])


def evaluate_records(records, strategy_type: str) -> dict:
    """评估一组回放样本的三线指标（胜率 / 盈亏比 / 期望收益 / 达标率）。

    口径（回放样本无入场/止损价，用 pct 口径近似）：
    - 胜率：eval_field 窗口（短线 pct_1d、波段/长线 pct_3d/pct_5d）盈利占比
    - 盈亏比（payoff ratio）：平均盈利幅度 / 平均亏损幅度
    - E(R) ≈ 平均收益（pct 均值）> 0
    - 达标率：hit_field >= hit_threshold 占比
    """
    win_meta = eval_window(strategy_type)
    eval_field = win_meta["eval_field"]
    hit_field = win_meta["hit_field"]
    hit_thr = win_meta["hit_threshold"]

    vals = [getattr(r, eval_field) for r in records if getattr(r, eval_field, None) is not None]
    n = len(vals)
    if n == 0:
        return {"n": 0, "win_rate": None, "payoff": None, "avg": None, "hit_rate": None,
                "eval_field": eval_field, "hit_threshold": hit_thr}

    wins = [v for v in vals if v > 0]
    losses = [abs(v) for v in vals if v <= 0]
    win_rate = len(wins) / n * 100
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    payoff = (avg_win / avg_loss) if avg_loss > 0 else None  # 无亏损样本时盈亏比无定义
    avg = sum(vals) / n
    hits = sum(1 for r in records if (getattr(r, hit_field, None) or 0) >= hit_thr)
    n_h = sum(1 for r in records if getattr(r, hit_field, None) is not None)
    hit_rate = hits / n_h * 100 if n_h else 0.0

    return {
        "n": n,
        "win_rate": round(win_rate, 1),
        "payoff": round(payoff, 2) if payoff is not None else None,
        "avg": round(avg, 2),
        "hit_rate": round(hit_rate, 1),
        "eval_field": eval_field,
        "hit_threshold": hit_thr,
    }


def run_backtest(start_date: str, end_date: str, test_ratio: float = 0.3) -> dict:
    """对回放样本按策略做样本外切分评估，返回结构化结果（训练/测试两段对比）。"""
    db = SessionLocal()
    try:
        dates = [
            r[0]
            for r in db.execute(
                select(StrategyEvolutionReplay.trade_date)
                .distinct()
                .where(
                    StrategyEvolutionReplay.trade_date >= start_date,
                    StrategyEvolutionReplay.trade_date <= end_date,
                )
                .order_by(StrategyEvolutionReplay.trade_date.asc())
            ).all()
        ]
        train_dates, test_dates = split_dates(dates, test_ratio)

        rows = (
            db.execute(
                select(StrategyEvolutionReplay).where(
                    StrategyEvolutionReplay.trade_date >= start_date,
                    StrategyEvolutionReplay.trade_date <= end_date,
                )
            )
            .scalars()
            .all()
        )
        train_set = set(train_dates)
        test_set = set(test_dates)

        groups: dict[str, dict] = {}
        for r in rows:
            g = groups.setdefault(r.strategy_type, {"train": [], "test": []})
            if r.trade_date in test_set:
                g["test"].append(r)
            else:
                g["train"].append(r)

        results = {}
        for stype, g in sorted(groups.items()):
            results[stype] = {
                "horizon": horizon_of(stype),
                "train": evaluate_records(g["train"], stype),
                "test": evaluate_records(g["test"], stype),
            }
        return {
            "dates": dates,
            "train_dates": train_dates,
            "test_dates": test_dates,
            "results": results,
        }
    finally:
        db.close()


def render_report(bt: dict) -> str:
    """把 run_backtest 结果渲染为 markdown 评估报告。"""
    lines = [
        "# 回测评估报告（样本外）",
        "",
        f"- 样本区间：{bt['train_dates'][0] if bt['train_dates'] else '-'} ~ {bt['test_dates'][-1] if bt['test_dates'] else '-'}",
        f"- 训练段（调参）：{bt['train_dates']}",
        f"- 测试段（只评不调）：{bt['test_dates']}",
        "",
        "| 策略 | 周期 | 训练样本 | 训练胜率 | 训练达标率 | 测试样本 | 测试胜率 | 测试达标率 | 测试盈亏比 | 测试E(R) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for stype, r in bt["results"].items():
        tr, te = r["train"], r["test"]
        def _cell(x):
            return "—" if x is None else str(x)
        lines.append(
            f"| {stype} | {r['horizon']} | {tr['n']} | {_cell(tr['win_rate'])}% | {_cell(tr['hit_rate'])}% "
            f"| {te['n']} | {_cell(te['win_rate'])}% | {_cell(te['hit_rate'])}% "
            f"| {_cell(te['payoff'])} | {_cell(te['avg'])}% |"
        )
    lines += [
        "",
        "> 口径：胜率/达标率按策略周期窗口（短线 1 日、波段/长线 3/5 日）；",
        "> 盈亏比 = 平均盈利幅度 / 平均亏损幅度；E(R) ≈ 平均收益（pct），>0 为正期望。",
        "> 测试段只评不调——参数若在训练段调优，测试段表现才代表样本外真实能力。",
    ]
    return "\n".join(lines)
