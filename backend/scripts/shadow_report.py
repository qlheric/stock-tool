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
from app.services.rate_label import format_rate, label_only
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


def _group_metrics(rows: list[dict], *, domain: str, how: str) -> dict:
    """一组（已算好 ret）的逐笔胜率/盈亏比/E(R)/最大回撤 —— **带域三件**。

    F13（`20260926-1230` 派单 §一.2）：本组四个量**全部随域变化**（同一批 `rets`
    按不同切片分组，结论可以差一个数量级）⇒ 随组返回 `domain = {name, how, n}`，
    供每个率出口 `format_rate()` / `label_only()` 直接取用。`domain`/`how` 由**调用方**
    给（只有调用方知道这组是怎么切出来的），`how` 必须写「怎么切」。
    """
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
        "domain": {"name": domain, "how": how, "n": len(rets)},
    }


def _fmt_payoff(v) -> str:
    return f"{v:.2f}" if v is not None else "—"


def _fmt_pct(v) -> str:
    return f"{v:+.2f}" if v is not None else "—"


# ───────────────────── F13：随域变化的量的唯一出口（复用 1957 形态，不造第二套） ─────────────────────

def _cell(value, m: dict, *, kind: str) -> str:
    """把一个「随域变化的量」渲染成带域标签的单元格。

    - `kind='rate'`：率（胜率/E(R)/最大回撤，带 `%`）→ `rate_label.format_rate`；
    - `kind='ratio'`：盈亏比（**倍数不是率**）→ 值 + `format_rate` 同模板的 `label_only`，
      单位写进 `how`；
    - `m['n_ret'] == 0`：**不印率**（新制③：n=0 须说明，不得印「0.0%」这种假率）。
    """
    d = m["domain"]
    if m["n_ret"] == 0:
        return "—（n=0，不印率）"
    if kind == "rate":
        return format_rate(value, domain=d["name"], how=d["how"], n=d["n"])
    return "%s%s" % (_fmt_payoff(value) if value is not None else "—",
                     label_only(domain=d["name"], how=d["how"], n=d["n"]))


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

        m_old = _group_metrics(old, domain="旧组（过滤前全部入选）",
                               how="计算样本中 action 不限、有前向收益的全部笔")
        m_new = _group_metrics(new, domain="新组（方向过滤 kept）",
                               how="计算样本中 action=='kept' 且有前向收益的笔")
        print("【整体 旧 vs 新】（逐笔胜率/盈亏比/E(R) 含 0.2% 成本；率均带域标签）")
        for _tag, _m in (("旧", m_old), ("新", m_new)):
            print(f"{_tag:<4}{_m['n_ret']:>5}  "
                  f"{_cell(_m['win_rate'], _m, kind='rate')} ｜ "
                  f"{_cell(_m['payoff'], _m, kind='ratio')} ｜ "
                  f"{_cell(_m['er'], _m, kind='rate')} ｜ "
                  f"{_cell(_m['max_dd'], _m, kind='rate')}")
        print()

        # 三方向对比（2026-09-22 加：低量能 / 反转 / 动态因子组合，同一入口三组影子并列）
        def _direction_of(stg: str) -> str:
            if stg.endswith("_reversal"):
                return "反转"
            if stg.endswith("_combo"):
                return "动态组合"
            return "低量能"

        print("【三方向对比】（同入口影子，按 direction 后缀分组；kept 组）")
        _suffix_of = {"低量能": "strategy 无 _reversal/_combo 后缀",
                      "反转": "strategy 后缀 == _reversal",
                      "动态组合": "strategy 后缀 == _combo"}
        for label in ("低量能", "反转", "动态组合"):
            sub = [c for c in computed if c["action"] == "kept" and _direction_of(c["strategy"]) == label]
            m = _group_metrics(sub, domain=label,
                               how="%s，且 action=='kept'、该笔有前向收益" % _suffix_of[label])
            print(f"{label:<10}{m['n_ret']:>5}  "
                  f"{_cell(m['win_rate'], m, kind='rate')} ｜ "
                  f"{_cell(m['payoff'], m, kind='ratio')} ｜ "
                  f"{_cell(m['er'], m, kind='rate')} ｜ "
                  f"{_cell(m['max_dd'], m, kind='rate')}")
        print()

        # 分环境切片（新组 kept）
        print("【分环境切片（新组 kept，按 regime 四态）】")
        for regime in ("冰点", "退潮", "复苏", "高潮", None):
            sub = [c for c in new if c["regime"] == regime]
            if not sub:
                continue
            _rg = str(regime or "样本不足")
            m = _group_metrics(sub, domain="环境=%s" % _rg,
                               how="regime==%r 且 action=='kept'、该笔有前向收益" % (regime,))
            print(f"{_rg:<8}{m['n_ret']:>5}  "
                  f"{_cell(m['win_rate'], m, kind='rate')} ｜ "
                  f"{_cell(m['payoff'], m, kind='ratio')} ｜ "
                  f"{_cell(m['er'], m, kind='rate')}")
        print()

        # 三线达标判定（新组 kept）
        print("【三线达标判定（新组 kept，三条件：逐笔胜率/盈亏比/E(R)）】")
        for line in ("short", "mid", "long"):
            sub = [c for c in new if c["line"] == line]
            m = _group_metrics(sub, domain="三线=%s" % line,
                               how="line_of(strategy)=='%s' 且 action=='kept'、该笔有前向收益" % line)
            if m["n_ret"] == 0:
                print(f"{line:<6}{0:>5}  —（n=0，不印率）  样本不足")
                continue
            wr = m["win_rate"] or 0.0        # 判定口径不动（判据参数与改前同一个 wr/payoff/er）
            er = m["er"]
            ev = evaluate_line(line, wr, m["payoff"], er)
            verdict = "✅ 三条件全过" if ev["all_passed"] else f"差（{ev['passed']}/3）"
            print(f"{line:<6}{m['n_ret']:>5}  "
                  f"{_cell(m['win_rate'], m, kind='rate')} ｜ "
                  f"{_cell(m['payoff'], m, kind='ratio')} ｜ "
                  f"{_cell(er, m, kind='rate')}  {verdict}")
        print()

        # 反事实：被过滤票
        print("【反事实：被方向过滤剔除的票】（看是否误杀赢家）")
        if not excluded:
            print("  （无被剔除样本）")
        else:
            # F13 逐处结论（`20260926-1230` §二「可申请豁免，但须逐处理由，不许整文件豁免」）：
            #   本表是**逐笔明细**，域在**块首声明一次**即满足「域唯一 + 定义已声明」；
            #   逐行再贴标签会把 20 行 × 2 列撑成不可读，且逐笔 n=1 不构成统计域。
            m_ex = _group_metrics(excluded, domain="被剔除票（action==excluded）",
                                  how="action=='excluded' 且该笔有前向收益（单笔收益含 0.2% 成本）")
            if m_ex["n_ret"]:
                print("  域声明: " + label_only(
                    domain=m_ex["domain"]["name"],
                    how=m_ex["domain"]["how"] + "；量能分位列=shadow_pick.dir_pct 原值"
                                                 "（低量能方向分位，全样本口径，非率）",
                    n=m_ex["n_ret"]))
            else:
                print("  域声明: （n=0，不印率）")
            print(f"{'日期':<12}{'策略':<18}{'代码':<12}{'名称':<10}{'量能分位':>8}{'收益%':>10}{'退出':>6}")
            for c in sorted(excluded, key=lambda x: -(x["score_old"] or 0))[:20]:
                print(f"{c['date']:<12}{c['strategy']:<18}{c['ts_code']:<12}{c['name']:<10}"
                      f"{(c['dir_pct'] if c['dir_pct'] is not None else float('nan')):>8.2f}"
                      f"{c['ret']*100:>10.2f}{c['reason']:>6}")
        print("=" * 74)
    finally:
        db.close()


if __name__ == "__main__":
    main()
