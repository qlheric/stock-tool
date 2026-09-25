"""影子模式对比报告：三件套方向过滤的「旧 vs 新」两组对比（≥10 交易日）。

用途（先影子、后切换的判据）：shadow_pick 累积 ≥10 交易日后，本脚本对比
  - 旧组 = 过滤前全部入选（score_old）
  - 新组 = 方向过滤保留（action=kept，score_new）
三条件（逐笔胜率/盈亏比/E(R)，含 0.2% 成本）按三线分开报达标判定，并输出
分环境切片 + 反事实被过滤票，供 DSH 拍板是否把 DIR_FILTER_ACTIVE 翻 True。

用法（在 backend/ 目录下执行，只读，不建表不改库）：
    DATABASE_URL=sqlite:///G:/workagent1/stock-tool/data/stock_tool_test.db \
    python -m scripts.shadow_report

口径说明（与 0155 锁档表对齐）：
  - 单笔收益用 exit_rules.exit_return：后复权日内 low 判止损、同日双触发取止损、
    分线 stop_pct/hold_days 取自 three_piece_config（short -10%/3、mid -8%/5、long -5%/10）；
  - 成本 0.2%/期（双向，exit_rules.DEFAULT_COST=0.002）；
  - 入场价用选股日收盘价（ponytail: morning 竞价价与收盘价有差，但这里是「旧 vs 新」
    相对对比，绝对偏差在两组间抵消；若要做绝对 P&L 复现，再补 shadow_pick.entry_price 字段）。
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.kline import KlineDaily
from app.models.shadow_pick import ShadowPick
from app.services.exit_rules import DEFAULT_COST, exit_return, summarize_exits
from app.services.three_piece_config import HORIZON_TO_LINE, hold_for_strategy, stop_for_strategy
from app.services.trading_style import horizon_of, evaluate_line

logger = get_logger("shadow_report", "calc")

MIN_DATES = 10


def line_of(strategy: str) -> str:
    """策略 → 三线（short/mid/long），经 horizon → HORIZON_TO_LINE 归并。"""
    return HORIZON_TO_LINE.get(horizon_of(strategy), "mid")


def _forward_return(db, ts_code: str, pick_date: str, stop_pct: float, hold: int) -> dict | None:
    """单笔前向收益：选股日收盘入场 → 之后 hold 日内止损/到期退出（含 0.2% 成本）。"""
    entry_row = db.execute(
        select(KlineDaily).where(
            KlineDaily.ts_code == ts_code, KlineDaily.trade_date == pick_date
        )
    ).scalar_one_or_none()
    if entry_row is None or not entry_row.close:
        return None
    fwd = (
        db.execute(
            select(KlineDaily)
            .where(KlineDaily.ts_code == ts_code, KlineDaily.trade_date > pick_date)
            .order_by(KlineDaily.trade_date.asc())
            .limit(hold)
        )
        .scalars()
        .all()
    )
    if not fwd:
        return None
    opens = [k.open for k in fwd]
    highs = [k.high for k in fwd]
    lows = [k.low for k in fwd]
    closes = [k.close for k in fwd]
    factors = [k.adj_factor for k in fwd]
    r = exit_return(
        entry_row.close, opens, highs, lows, closes,
        adj_factors=factors, entry_adj_factor=entry_row.adj_factor,
        stop_pct=stop_pct, hold=hold, cost=DEFAULT_COST,
    )
    return {"ret": r.exit_ret, "reason": r.exit_reason, "days": r.days_held,
            "entry": entry_row.close}


def _max_dd(dated_rets: list[tuple[str, float]]) -> float:
    """按日期序的逐笔权益曲线最大回撤（%）。"""
    if not dated_rets:
        return 0.0
    eq = 1.0
    peak = 1.0
    mdd = 0.0
    for _, r in sorted(dated_rets):
        eq *= (1.0 + r)
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1.0)
    return round(mdd * 100, 2)


def _group_metrics(rows: list[dict]) -> dict:
    """一组（已算好 ret）的逐笔胜率/盈亏比/E(R)/最大回撤。"""
    rets = [r["ret"] for r in rows if r.get("ret") is not None]
    s = summarize_exits(rets, cost=0.0)  # ret 已含成本，cost=0 不重复扣
    dated = [(r["date"], r["ret"]) for r in rows if r.get("ret") is not None]
    return {
        "n_total": len(rows),
        "n_ret": len(rets),
        "win_rate": s["win_rate"],
        "payoff": s["payoff"],
        "er": s["er"],
        "max_dd": _max_dd(dated),
    }


def _fmt_payoff(v) -> str:
    return f"{v:.2f}" if v is not None else "—"


def _fmt_pct(v) -> str:
    return f"{v:+.2f}" if v is not None else "—"


def main() -> None:
    db = SessionLocal()
    try:
        try:
            picks = db.execute(select(ShadowPick).order_by(ShadowPick.date.asc())).scalars().all()
        except Exception as exc:  # noqa: BLE001
            print(f"[影子报告] 读取 shadow_pick 失败（表不存在？）: {exc}")
            return
        if not picks:
            print("[影子报告] shadow_pick 无数据。先跑三入口积累影子样本。")
            return

        # 逐笔算前向收益
        computed = []
        for p in picks:
            line = line_of(p.strategy)
            stop_pct = stop_for_strategy(p.strategy)
            hold = hold_for_strategy(p.strategy)
            r = _forward_return(db, p.ts_code, p.date, stop_pct, hold)
            if r is None:
                continue
            computed.append({
                "date": p.date, "strategy": p.strategy, "ts_code": p.ts_code,
                "symbol": p.symbol, "name": p.name, "action": p.action,
                "score_old": p.score_old, "score_new": p.score_new,
                "dir_pct": p.dir_pct, "regime": p.regime, "line": line, **r,
            })

        dates = sorted({c["date"] for c in computed})
        old = computed                                   # 旧组 = 全部入选
        new = [c for c in computed if c["action"] == "kept"]   # 新组 = 过滤保留
        excluded = [c for c in computed if c["action"] == "excluded"]

        print("=" * 74)
        print("影子模式对比报告：三件套方向过滤（旧 vs 新）")
        print("=" * 74)
        print(f"交易日数: {len(dates)}（{'' if len(dates) >= MIN_DATES else '⚠️ 不足 ' + str(MIN_DATES) + ' 个交易日，仅展示不判定'}）")
        print(f"样本(有前向收益): 旧 {len(old)} 笔 / 新 {len(new)} 笔 / 被剔除 {len(excluded)} 笔")
        print()

        m_old = _group_metrics(old)
        m_new = _group_metrics(new)
        print("【整体 旧 vs 新】（逐笔胜率/盈亏比/E(R) 含 0.2% 成本）")
        print(f"{'组':<4}{'样本':>5}{'胜率%':>8}{'盈亏比':>8}{'E(R)%/期':>9}{'最大回撤%':>10}")
        print(f"{'旧':<4}{m_old['n_ret']:>5}{m_old['win_rate'] or 0:>8.1f}"
              f"{_fmt_payoff(m_old['payoff']):>8}{_fmt_pct(m_old['er']):>9}{m_old['max_dd']:>10}")
        print(f"{'新':<4}{m_new['n_ret']:>5}{m_new['win_rate'] or 0:>8.1f}"
              f"{_fmt_payoff(m_new['payoff']):>8}{_fmt_pct(m_new['er']):>9}{m_new['max_dd']:>10}")
        print()

        # 三方向对比（2026-09-22 加：低量能 / 反转 / 动态因子组合，同一入口三组影子并列）
        def _direction_of(stg: str) -> str:
            if stg.endswith("_reversal"):
                return "反转"
            if stg.endswith("_combo"):
                return "动态组合"
            return "低量能"

        print("【三方向对比】（同入口影子，按 direction 后缀分组；kept 组）")
        print(f"{'方向':<10}{'样本':>5}{'胜率%':>8}{'盈亏比':>8}{'E(R)%/期':>9}{'最大回撤%':>10}")
        for label in ("低量能", "反转", "动态组合"):
            sub = [c for c in computed if c["action"] == "kept" and _direction_of(c["strategy"]) == label]
            m = _group_metrics(sub)
            if m["n_ret"] == 0:
                print(f"{label:<10}{0:>5}    —     —     —      —")
                continue
            print(f"{label:<10}{m['n_ret']:>5}{m['win_rate'] or 0:>8.1f}"
                  f"{_fmt_payoff(m['payoff']):>8}{_fmt_pct(m['er']):>9}{m['max_dd']:>10}")
        print()

        # 分环境切片（新组 kept）
        print("【分环境切片（新组 kept，按 regime 四态）】")
        print(f"{'regime':<8}{'样本':>5}{'胜率%':>8}{'盈亏比':>8}{'E(R)%':>8}")
        for regime in ("冰点", "退潮", "复苏", "高潮", None):
            sub = [c for c in new if c["regime"] == regime]
            if not sub:
                continue
            m = _group_metrics(sub)
            print(f"{str(regime or '样本不足'):<8}{m['n_ret']:>5}{m['win_rate'] or 0:>8.1f}"
                  f"{_fmt_payoff(m['payoff']):>8}{_fmt_pct(m['er']):>8}")
        print()

        # 三线达标判定（新组 kept）
        print("【三线达标判定（新组 kept，三条件：逐笔胜率/盈亏比/E(R)）】")
        print(f"{'线':<6}{'样本':>5}{'胜率%':>8}{'盈亏比':>8}{'E(R)%':>8}  达标判定")
        for line in ("short", "mid", "long"):
            sub = [c for c in new if c["line"] == line]
            m = _group_metrics(sub)
            if m["n_ret"] == 0:
                print(f"{line:<6}{0:>5}    —     —     —   样本不足")
                continue
            wr = m["win_rate"] or 0.0
            er = m["er"]
            ev = evaluate_line(line, wr, m["payoff"], er)
            verdict = "✅ 三条件全过" if ev["all_passed"] else f"差（{ev['passed']}/3）"
            print(f"{line:<6}{m['n_ret']:>5}{wr:>8.1f}{_fmt_payoff(m['payoff']):>8}"
                  f"{_fmt_pct(er):>8}  {verdict}")
        print()

        # 反事实：被过滤票
        print("【反事实：被方向过滤剔除的票】（看是否误杀赢家）")
        if not excluded:
            print("  （无被剔除样本）")
        else:
            print(f"{'日期':<12}{'策略':<18}{'代码':<12}{'名称':<10}{'量能分位':>8}{'收益%':>8}{'退出':>6}")
            for c in sorted(excluded, key=lambda x: -(x["score_old"] or 0))[:20]:
                print(f"{c['date']:<12}{c['strategy']:<18}{c['ts_code']:<12}{c['name']:<10}"
                      f"{(c['dir_pct'] if c['dir_pct'] is not None else float('nan')):>8.2f}"
                      f"{c['ret']*100:>8.2f}{c['reason']:>6}")
        print("=" * 74)
    finally:
        db.close()


if __name__ == "__main__":
    main()
