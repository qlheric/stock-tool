"""终极策略四层数据服务 —— 混合动态策略的每日决策产出（2026-09-22 立）。

四层（老大 2026-09-22 认可「一天一个决策的作战指挥台」）：
  ① 决策层 decision：环境四态 + 出手/空仓 + 仓位档 + 可信度
  ② 组合层 portfolio：今日选股按策略分组 + 权重（风险硬钳）
  ③ 执行层 execution：每只股止损/入场 + 封板可成交性
  ④ 验证层 validation：hybrid 引擎 3 年组合级回测净值（方向占位）

数据源：
  - 环境：regime_service.get_market_state（四态 + 仓位系数，滚动分位，反前视）
  - 选股：strategy_evolution（今日 trade_date 记录，含 entry_price/stop_price/risk_pct）
  - 封板：kline_daily pre_close + close → market_rules 涨停判断
  - 验证：app.quant.hybrid.run_hybrid（3 年回测，方向「低量能」为现状占位，待进化）

注意：本 service 的①②③层是**实时快照**（读当日已落库的选股与行情）；④层是**历史回测**
（3 年，慢），独立函数 `get_validation()`，避免主接口每次重跑。
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.evolution import StrategyEvolution
from app.models.kline import KlineDaily
from app.models.master_strategy import EvolutionRound
from app.models.selection_run import SelectionRun
from app.quant import market_rules
from app.services.regime_service import get_market_state

logger = get_logger("ultimate_strategy", "calc")


def _latest_trade_date(db) -> str | None:
    return db.execute(select(func.max(KlineDaily.trade_date))).scalar()


def _selection_state(db, date: str | None) -> dict:
    """选股层三态（**唯一判据** —— DSH 单 `20260925-1840` §二.4 ＋ `20260925-1921` §三.2，禁第二份）。

    ① `ok`    ：该日选股侧有记录 ⇒ 有候选；
    ② `empty` ：选股侧 0 条 **且** 完成记录在、其 `qualified_count == 0` ⇒ **已跑完**、今日无合格；
    ③ `failed`：其余 —— 无完成记录 = **未跑／中断／指标未就绪**；记录与库内条数矛盾；查询异常。

    完成凭据 = 表 `selection_run`（`evolution_service._record_selection_completion()` **唯一生产**，
    与选股行**同一次 commit** 落库）。**本版不再用 `evolution_round` 判 ②** ——
    `20260925-1921` §二 裁定：「轮次在、选股侧 0 条」那种形态连系统自己都不认（`jobs.py:460`
    会重跑），该落 ③；旧版拿它凑 ② 等于**把死代码当功能**（② 在本仓永远不可达）。

    `evidence` 里的 `round_exists` / `round_no` 仍**保留登记**（便于与 `jobs.py:460` 的兜底判据
    互相对照），但**不参与判定** —— 判定只看「有无完成记录 ＋ 记录里的合格数」。

    **判定次序**（为何 `picked > 0` 排在最前）：候选行只可能由选股层自己写出来 ⇒ 「有候选」
    是比「有记录」更硬的事实，且它正是页面消费的对象；若哪天记录写入环节单独坏掉，
    页面不会把「明明选出了票」误报成失败。§三.2 的 ①② 两种输入（记录在＋>0 / 记录在＋0）
    在本次序下分别落 `ok` / `empty`，与派单 §四.1 的三态造输入逐条对齐。

    与 `jobs.py:460`（`round_exists and rec_n > 0` ⇒ 跳过重跑）的关系（派单 §三.3 要求显式写清）：
    本条答的是「**给用户看的三态**」，那条答的是「**要不要重跑**」，两条判据**目的不同故可并存**，
    且**同口径可互释** —— 本函数的 `evidence.candidate_count` 与那条的 `rec_n` 是**同一个量具**
    （`jobs._screener_record_count`）。推论：`empty` 态下 `rec_n == 0` ⇒ 21:00 兜底**仍会重跑**
    record，这是**有意的**（「跑了但没出东西」确实该重试，DSH §三.3 例）；重跑成功后记录被幂等
    更新（`ran_at` 刷新），状态随之可能转为 `ok`。

    ⚠ `empty` **只陈述数据层事实**（跑完了、落库 0 条），**不判「正常/异常」** —— 异常与否由
    `evolution_service` 3.55 的「全 0 告警」独立负责（指标就绪＋13 条全 0 ⇒ 它报疑似故障）。
    两条判据目的不同，`empty` 与「全 0 告警」同时成立并不矛盾。
    """
    checked_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        if not date:
            return {
                "state": "failed",
                "reason": "无可用数据日期（kline_daily 为空）⇒ 选股层无从判定",
                "as_of": None,
                "checked_at": checked_at,
                "evidence": {
                    "candidate_count": 0, "round_exists": False, "round_no": None,
                    "run_ran_at": None, "run_qualified": None, "run_as_of": None,
                },
            }
        picked = int(
            db.execute(
                select(func.count(StrategyEvolution.id)).where(StrategyEvolution.trade_date == date)
            ).scalar()
            or 0
        )
        round_no = db.execute(
            select(EvolutionRound.round_no).where(EvolutionRound.trade_date == date)
        ).scalars().first()
        run = db.execute(
            select(SelectionRun.ran_at, SelectionRun.qualified_count, SelectionRun.as_of).where(
                SelectionRun.trade_date == date
            )
        ).first()
        evidence = {
            "candidate_count": picked,
            "round_exists": round_no is not None,
            "round_no": round_no,
            # 完成记录三项：**登记/对账用**，只有 `run` 在否 ＋ `run_qualified` 参与判定
            "run_ran_at": run[0] if run is not None else None,
            "run_qualified": int(run[1] or 0) if run is not None else None,
            "run_as_of": run[2] if run is not None else None,
        }
        if picked > 0:
            return {"state": "ok", "reason": "", "as_of": date, "checked_at": checked_at,
                    "evidence": evidence}
        if run is not None and int(run[1] or 0) == 0:
            return {"state": "empty",
                    "reason": (f"选股层完成记录在（{run[0]} 跑完）、当日合格 0 条"
                               f" ⇒ 已跑完、今日无合格候选"),
                    "as_of": date, "checked_at": checked_at, "evidence": evidence}
        if run is not None:
            # 记录称合格 >0、库内却 0 条 ⇒ 记录与数据矛盾：不掩盖，落 failed 并写清是哪一边
            return {"state": "failed",
                    "reason": (f"{date} 完成记录称合格 {int(run[1] or 0)} 条、库内选股侧 0 条"
                               f" ⇒ 记录与数据不一致，选股层未产出可信结果"),
                    "as_of": date, "checked_at": checked_at, "evidence": evidence}
        return {"state": "failed",
                "reason": (f"{date} 无选股层完成记录且选股侧 0 条 ⇒ 选股层未产出"
                           f"（未跑／中断／指标未就绪）"),
                "as_of": date, "checked_at": checked_at, "evidence": evidence}
    except Exception as exc:  # noqa: BLE001
        logger.warning("选股层三态判定失败: %s", exc)
        return {"state": "failed", "reason": f"选股层状态查询异常：{exc}",
                "as_of": date, "checked_at": checked_at,
                "evidence": {"candidate_count": None, "round_exists": None, "round_no": None,
                             "run_ran_at": None, "run_qualified": None, "run_as_of": None}}


def _limit_ok(db, ts_code: str) -> bool | None:
    """涨停封板可成交性：收盘 < 涨停价 ⇒ 可买；>= 涨停价 ⇒ 买不进（一字板/封死）。"""
    row = db.execute(
        select(KlineDaily.close, KlineDaily.pre_close)
        .where(KlineDaily.ts_code == ts_code)
        .order_by(KlineDaily.trade_date.desc())
        .limit(1)
    ).first()
    if row is None or row[0] is None or row[1] is None:
        return None  # 无数据，无法判（上层处理）
    return market_rules.can_buy_at(row[0], row[1], ts_code)


def get_decision(date: str | None = None) -> dict:
    """① 决策层：今天出手吗、出多少。"""
    db = SessionLocal()
    try:
        if date is None:
            date = _latest_trade_date(db)
        ms = get_market_state(date)
        scale = ms.get("scale", 1.0)
        action = "空仓" if (scale is not None and scale <= 0) else "出手"
        # 仓位档：scale 0 → 空仓；>0 → 标准（未来按环境细分 轻/标准/重）
        position_level = "空仓" if (scale is not None and scale <= 0) else "标准"
        return {
            "date": date,
            "env": ms.get("state"),
            "action": action,
            "position_level": position_level,
            "scale": scale,
            "allow": ms.get("allow"),
            "data_as_of": ms.get("data_as_of"),
            "reason": ms.get("reason", ""),
        }
    finally:
        db.close()


def get_portfolio(date: str | None = None) -> dict:
    """② 组合层：今日选股按策略分组 + 权重。"""
    db = SessionLocal()
    try:
        if date is None:
            date = _latest_trade_date(db)
        rows = db.execute(
            select(StrategyEvolution).where(StrategyEvolution.trade_date == date)
        ).scalars().all()
        by_strategy: dict[str, list] = defaultdict(list)
        for r in rows:
            by_strategy[r.strategy_type].append(r)

        strategies = []
        for st, items in sorted(by_strategy.items(), key=lambda kv: -len(kv[1])):
            scores = [x.score for x in items if x.score is not None]
            strategies.append({
                "strategy_type": st,
                "count": len(items),
                "avg_score": round(sum(scores) / len(scores), 2) if scores else None,
            })
        return {
            "date": date,
            "total_picks": len(rows),
            "strategy_count": len(strategies),
            "strategies": strategies,
        }
    finally:
        db.close()


def select_top_n(date: str | None = None, n: int = 5) -> list:
    """从今日选股精选 top N（人力可操作持仓，老大 2026-09-22 定：≤5 只集中）。

    排序：score 降序（v1 口径，未来接进化权重 × score）。AI 算力可广（候选池上百只），
    执行面必须窄（人买得进、盯得过来）。
    """
    db = SessionLocal()
    try:
        if date is None:
            date = _latest_trade_date(db)
        rows = db.execute(
            select(StrategyEvolution).where(StrategyEvolution.trade_date == date)
        ).scalars().all()
        # 排序：有止损价优先（可执行「破位快止损」），再按 score 降序。
        # 无止损的股票无法执行止损纪律，不进人力持仓（除非有止损的不足 n 只）。
        rows.sort(key=lambda r: (0 if r.stop_price is not None else 1,
                                 -(r.score if r.score is not None else -1.0)))
        # 按 ts_code 去重（同一只股票被多策略命中时，只保留 score 最高的一条）
        seen: set = set()
        deduped = []
        for r in rows:
            code = r.ts_code or r.symbol
            if code in seen:
                continue
            seen.add(code)
            deduped.append(r)
            if len(deduped) >= n:
                break
        return deduped
    finally:
        db.close()


def get_execution(date: str | None = None, top_n: int = 5) -> dict:
    """③ 执行层：精选 top N（人力可操作）每只股止损/入场 + 封板可成交性。"""
    db = SessionLocal()
    try:
        if date is None:
            date = _latest_trade_date(db)
        all_rows = db.execute(
            select(func.count(StrategyEvolution.id))
            .where(StrategyEvolution.trade_date == date)
        ).scalar() or 0
        rows = select_top_n(date, top_n)
        picks = []
        for r in rows:
            ts = r.ts_code or r.symbol
            picks.append({
                "ts_code": ts,
                "symbol": r.symbol,
                "name": r.name,
                "strategy_type": r.strategy_type,
                "score": r.score,
                "entry_price": r.entry_price,
                "stop_price": r.stop_price,
                "risk_pct": r.risk_pct,
                "limit_ok": _limit_ok(db, ts) if ts else None,  # True=可买/False=涨停封板/None=无数据
            })
        return {
            "date": date,
            "candidate_count": all_rows,   # AI 候选池规模（广）
            "top_n": top_n,                # 人力持仓上限（窄）
            "count": len(picks),
            "picks": picks,
        }
    finally:
        db.close()


def get_validation() -> dict | None:
    """④ 验证层：读混合动态策略 3 年回测缓存（由 `dsh_build_ultimate_validation.py` 生成）。

    回测慢（加载 3 年数据 + 逐日循环），故预计算落 `data/ultimate_validation.json`，API 只读。
    """
    try:
        import json

        from app.core.config import DATA_DIR

        p = DATA_DIR / "ultimate_validation.json"
        if not p.exists():
            return None
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:  # noqa: BLE001
        logger.warning("验证层读取失败: %s", exc)
        return None


def get_ultimate_strategy(date: str | None = None) -> dict:
    """四层数据总装（①②③实时 + ④验证层缓存）。

    顶层 `selection_state` = 选股层三态（`ok`/`empty`/`failed` ＋ `reason` ＋ `as_of` ＋ 采集刻），
    由 `_selection_state()` **一处**判定后下发给全部三层共用同一 `date`（原先三层各自
    `_latest_trade_date()` 会各查一次库，且与状态判定的日期有分叉风险）。
    """
    db = SessionLocal()
    try:
        if date is None:
            date = _latest_trade_date(db)
        selection = _selection_state(db, date)
    finally:
        db.close()
    return {
        "selection_state": selection,
        "decision": get_decision(date),
        "portfolio": get_portfolio(date),
        "execution": get_execution(date),
        "validation": get_validation(),
    }
