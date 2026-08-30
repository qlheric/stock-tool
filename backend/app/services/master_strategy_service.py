"""策略自我进化中枢：所有选股策略按天/环境/板块汇总 → 胜率验证 → 终极策略 → 下发权重 → 循环迭代。

闭环管线（run_evolution_round 每日收盘后执行）：
1. 汇总：读 strategy_evolution 已回填记录，按 环境×板块×策略 分组
2. 验证：统计每组 1/3/5 日胜率/达标率/平均收益
3. 提炼：写入 master_strategy（终极策略中枢），标 强化/稳定/观察/淘汰
4. 下发：更新 strategy_skill_weight（各选股功能实际读取的权重）
5. 迭代：写 evolution_round 快照（技能分布/权重调整/本轮结论）

板块维度：industry 类策略的 factors JSON 含 industry 字段；其他策略归"全部"，
额外按个股所属行业（StockBoard）扩展板块维度。
"""
import datetime as dt
import json

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.logging import get_logger

logger = get_logger("master_evol", "calc")

MIN_SAMPLES = 10  # 提炼最小样本
HIT_3D_THRESHOLD = 3.0  # 达标：3日≥3%

# 独立战法（2026-08-28 用户定位）：微龙战法/A杀反抽 是"独立战法"——基于原始提示词主逻辑的
# 固定规则战法，不是"正常"选股策略；**不参与终极进化**：
# 不进 master_strategy 提炼、不下发 strategy_skill_weight 权重、不列入终极策略建议，
# 权重恒为 1.0（中性）。与早盘宝/尾盘宝"独立功能"的区别：后者有自身维度独立进化
# (morning_dim/tail 板块)，前者完全独立（战法逻辑由提示词定义，进化不干预）。
INDEPENDENT_TACTICS = {"microdragon", "rebound"}

# 独立功能（2026-08-28 用户定位）：早盘宝/尾盘宝 是"独立功能"——依托自身竞价/盘面数据挑股。
# 与独立战法不同，它们**有自身维度/板块的独立进化**（morning_dim 能力维度、tail 板块级权重）；
# 但其**整体层**（board='全部' 的汇总权重）不参与终极进化的淘汰判定——展示为"独立/1.0"，
# 避免 master 用通用池短期胜率对整体误判"淘汰"污染终极策略建议/仪表盘（选股侧本就 allow_elimination=False）。
INDEPENDENT_FUNCTIONS = {"morning", "tail"}
# 注意：淘汰不放进 STATUS_RULES——(0,0) 下限恒真会让任何样本≥10 的策略优先命中淘汰，
# 单日极端行情（10 只全亏）就会误杀整策略。淘汰由 _status_for 单独判断（需 n≥20 且胜率<40%）。
STATUS_RULES = [
    ("强化", 55.0, 40.0, 1.3),
    ("稳定", 45.0, 0.0, 1.0),
]  # (状态, 3日胜率下限, 达标率下限, 权重)
STATUS_OBSERVE = ("观察", 0.8)
# 淘汰判定最小样本：≥2 天样本（20 条）且胜率<40% 才淘汰，防止单日误杀
ELIMINATE_MIN_SAMPLES = 20

STRATEGY_CN = {
    "morning": "早盘宝", "tail": "尾盘宝", "industry": "行业精选",
    "microdragon": "微龙战法", "build_candidate": "建仓候选",
    "screener_breakout": "强势突破", "screener_pullback": "回踩低吸",
    "screener_bottom_reversal": "底部反转", "screener_trend_follow": "趋势跟随",
    "screener_oversold_bounce": "超跌反弹",
    "watch_trend_breakout": "关注·突破", "watch_trend_pullback": "关注·低吸",
    "watch_trend_follow": "关注·趋势", "watch_reversal_bottom": "关注·底部",
    "watch_reversal_oversold": "关注·超跌", "watch_momentum_limit": "关注·涨停",
    "watch_momentum_strong": "关注·放量",
}


def _strategy_cn(stype: str) -> str:
    return STRATEGY_CN.get(stype, stype)


def _horizon_label(stype: str) -> str:
    """策略周期标签（短线/波段/长线），供展示区分不同炒股类型。"""
    try:
        from app.services.trading_style import HORIZON_META, horizon_of

        return HORIZON_META[horizon_of(stype)]["label"]
    except Exception:  # noqa: BLE001
        return ""


# 淘汰判定最小样本：单日 10 条样本（如某策略当日 10 只遇极端行情全亏）不足以判定"策略差"，
# 误淘汰会把策略权重降到 0.3 导致后续选股被整体剔除（样本越少越难翻身）。
# 淘汰需 ≥2 天样本（20 条）且胜率 <40%；样本不足一律观察（宁缺毋滥）。
ELIMINATE_MIN_SAMPLES = 20


def _status_for(win3: float, hit3: float, n: int) -> tuple[str, float]:
    """按胜率/达标率/样本定状态与权重（宁缺毋滥：样本不足一律观察）。"""
    if n < MIN_SAMPLES:
        return STATUS_OBSERVE
    for status, wr_min, hr_min, weight in STATUS_RULES:
        if win3 >= wr_min and hit3 >= hr_min:
            return status, weight
    if win3 < 40.0 and n >= ELIMINATE_MIN_SAMPLES:
        return "淘汰", 0.3
    return STATUS_OBSERVE


def _board_of(db, ts_code: str) -> str:
    """个股所属行业（StockBoard 映射，无则"未分类"）。

    StockBoard 表字段为 symbol(6位代码)/board，须剥离 ts_code 的交易所后缀
    （600519.SH → 600519）再匹配。
    """
    try:
        from app.models.board import StockBoard

        symbol = (ts_code or "").split(".")[0]
        if not symbol:
            return "未分类"
        row = db.execute(
            select(StockBoard.board).where(StockBoard.symbol == symbol).limit(1)
        ).scalar_one_or_none()
        return row or "未分类"
    except Exception:  # noqa: BLE001
        return "未分类"


def run_evolution_round() -> dict:
    """执行一轮完整进化（每日收盘后调用）：汇总→验证→提炼→下发→记录。"""
    from app.models.evolution import StrategyEvolution
    from app.models.master_strategy import EvolutionRound, MasterStrategy, StrategySkillWeight

    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        # 1. 读已回填记录
        rows = db.execute(
            select(StrategyEvolution).where(StrategyEvolution.pct_3d.isnot(None))
        ).scalars().all()
        if not rows:
            logger.info("策略进化中枢：暂无已回填样本（数据积累中）")
            return {"round": 0, "records": 0, "skills": 0, "note": "样本积累中"}

        # 2. 分组：环境×板块×策略
        #    - industry：以 factors.industry 为板块
        #    - morning：按"竞价能力维度"拆分独立进化（功能属性，如 量比抢筹/高开1-5%/主力流入），
        #      一条记录命中多个能力维度则各计一份；无命中归"全部"维度
        #    - 其他策略：以个股所属行业 board 为板块
        groups: dict[tuple[str, str, str], list] = {}
        for r in rows:
            env = r.environment or "全部"
            if r.strategy_type == "industry":
                try:
                    board = json.loads(r.factors or "{}").get("industry", "全部")
                except Exception:  # noqa: BLE001
                    board = "全部"
                key = (env, board, r.strategy_type)
                groups.setdefault(key, []).append(r)
            elif r.strategy_type == "morning":
                dims = {}
                try:
                    dims = json.loads(r.factors or "{}").get("morning_dims", {})
                except Exception:  # noqa: BLE001
                    dims = {}
                if dims:
                    for dim in dims:
                        key = (env, f"morning_dim:{dim}", r.strategy_type)
                        groups.setdefault(key, []).append(r)
                else:
                    groups.setdefault((env, "全部", r.strategy_type), []).append(r)
            elif r.strategy_type == "tail":
                # 尾盘宝能力维度独立进化（D6①，2026-08-29，仿 morning_dim）：
                # 按命中能力维度拆分（一条记录命中多维度各计一份），无命中归"全部"
                dims = {}
                try:
                    dims = json.loads(r.factors or "{}").get("tail_dims", {})
                except Exception:  # noqa: BLE001
                    dims = {}
                if dims:
                    for dim in dims:
                        key = (env, f"tail_dim:{dim}", r.strategy_type)
                        groups.setdefault(key, []).append(r)
                else:
                    groups.setdefault((env, "全部", r.strategy_type), []).append(r)
            else:
                board = _board_of(db, r.ts_code) or "全部"
                key = (env, board, r.strategy_type)
                groups.setdefault(key, []).append(r)

        # 3. 提炼终极策略（master_strategy）
        now_s = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        skill_stats = {"强化": 0, "稳定": 0, "观察": 0, "淘汰": 0}
        strategy_summary: dict[str, dict] = {}
        weight_changes: dict[str, dict] = {}

        for (env, board, stype), items in groups.items():
            # 独立战法（微龙/A杀反抽）：不参与终极进化提炼（提示词定义战法，进化不干预）
            if stype in INDEPENDENT_TACTICS:
                continue
            # 周期匹配评估：短线用 1/3 日，波段/长线用 5 日（策略周期 vs 评估窗口对应）
            from app.services.trading_style import eval_window

            win_meta = eval_window(stype)
            eval_field = win_meta["eval_field"]
            hit_field = win_meta["hit_field"]
            hit_thr = win_meta["hit_threshold"]
            horizon_label = win_meta["label"]

            # 仅用评估窗口字段已回填的记录（如 5 日胜率需 5 日后数据；未回填不产生假 0 胜率）
            items_e = [x for x in items if getattr(x, eval_field, None) is not None]
            n = len(items_e)
            if n == 0:
                continue  # 该周期数据未积累，保持原状态（不更新）

            wins1 = sum(1 for x in items_e if (x.pct_1d or 0) > 0)
            wins_e = sum(1 for x in items_e if (getattr(x, eval_field, None) or 0) > 0)
            hits_e = sum(1 for x in items_e if (getattr(x, hit_field, None) or 0) >= hit_thr)
            avg3 = round(sum((x.pct_3d or 0) for x in items_e) / n, 2)
            avg_e = round(sum((getattr(x, eval_field, None) or 0) for x in items_e) / n, 2)
            wr1 = round(wins1 / n * 100, 1)
            wr_e = round(wins_e / n * 100, 1)
            hr_e = round(hits_e / n * 100, 1)
            status, weight = _status_for(wr_e, hr_e, n)
            if board == "全部" and stype in INDEPENDENT_FUNCTIONS:
                status, weight = "独立", 1.0  # 独立功能整体层标注（维度/板块层仍进化）
            skill_stats[status] = skill_stats.get(status, 0) + 1

            advice = (
                f"{env}市 · {board} · {_strategy_cn(stype)}（{horizon_label}）：样本{n}，"
                f"{eval_field[-3:]}胜率{wr_e}% / 达标率{hr_e}% / 均收益{avg_e:+.2f}%"
                + (f" → {status}（权重{weight}）" if n >= MIN_SAMPLES else " → 样本不足，观察")
            )
            exist = db.execute(
                select(MasterStrategy).where(
                    MasterStrategy.environment == env,
                    MasterStrategy.board == board,
                    MasterStrategy.strategy_type == stype,
                )
            ).scalar_one_or_none()
            if exist:
                exist.sample_count = n
                exist.win_rate_1d = wr1
                exist.win_rate_3d = wr_e
                exist.hit_rate_3d = hr_e
                exist.avg_3d = avg3
                exist.avg_5d = avg_e
                exist.status = status
                exist.weight = weight
                exist.advice = advice
                exist.last_updated = now_s
            else:
                db.add(
                    MasterStrategy(
                        environment=env, board=board, strategy_type=stype,
                        sample_count=n, win_rate_1d=wr1, win_rate_3d=wr_e,
                        hit_rate_3d=hr_e, avg_3d=avg3, avg_5d=avg_e,
                        status=status, weight=weight, advice=advice, last_updated=now_s,
                    )
                )
            # 按策略聚合摘要
            strategy_summary.setdefault(stype, {"n": 0, "wins": 0, "hits": 0, "avg3": 0.0})
            s = strategy_summary[stype]
            s["n"] += n
            s["wins"] += wins_e
            s["hits"] += hits_e
            s["avg3"] += avg3 * n

        # 4. 下发权重（strategy_skill_weight：两级架构 2026-08-28，b18/b19）
        #    L2 总兜底：(env, '全部', stype) —— 跨板块汇总（原 (env,stype) 语义，board='全部'）
        #    L1 板块级：(env, board, stype) —— 板块内单独进化，样本 ≥ MIN_SAMPLES 才写（防碎样本噪声）
        #    morning 能力维度：strategy_type='morning_dim:xx'，board='全部'（保持原机制）
        round_no = (db.execute(select(func.max(EvolutionRound.round_no))).scalar() or 0) + 1

        def _upsert_weight(env: str, board: str, stype: str, items: list, min_samples: int = 0) -> None:
            """按 (env, board, stype) 计算胜率并 upsert 权重；样本 < min_samples 不写（走回退链）。"""
            from app.services.trading_style import eval_window

            eval_base = "morning" if stype.startswith("morning_dim:") else stype
            if stype.startswith("tail_dim:"):
                eval_base = "tail"  # 尾盘宝维度沿用 tail 的周期评估窗口（短线/波段，3日）
            win_meta = eval_window(eval_base)
            eval_field = win_meta["eval_field"]
            hit_field = win_meta["hit_field"]
            hit_thr = win_meta["hit_threshold"]
            items_e = [x for x in items if getattr(x, eval_field, None) is not None]
            n = len(items_e)
            if n == 0 or n < min_samples:
                return
            wins_e = sum(1 for x in items_e if (getattr(x, eval_field, None) or 0) > 0)
            hits_e = sum(1 for x in items_e if (getattr(x, hit_field, None) or 0) >= hit_thr)
            wr_e = round(wins_e / n * 100, 1)
            hr_e = round(hits_e / n * 100, 1)
            status, weight = _status_for(wr_e, hr_e, n)
            if board == "全部" and stype in INDEPENDENT_FUNCTIONS:
                # 独立功能（早盘宝/尾盘宝）整体层：展示"独立/1.0"，不参与终极进化淘汰判定；
                # 真实进化在其维度层(morning_dim)与板块层(tail board)进行。
                status, weight = "独立", 1.0
            exist = db.execute(
                select(StrategySkillWeight).where(
                    StrategySkillWeight.environment == env,
                    StrategySkillWeight.board == board,
                    StrategySkillWeight.strategy_type == stype,
                )
            ).scalar_one_or_none()
            if exist:
                old_w = exist.weight
                exist.weight = weight
                exist.status = status
                exist.sample_count = n
                exist.win_rate_3d = wr_e
                exist.updated_round = round_no
                exist.last_updated = now_s
                if old_w != weight:
                    weight_changes[f"{env}|{board}|{stype}"] = {"from": old_w, "to": weight, "status": status}
            else:
                db.add(
                    StrategySkillWeight(
                        environment=env, board=board, strategy_type=stype, weight=weight,
                        status=status, sample_count=n, win_rate_3d=wr_e,
                        updated_round=round_no, last_updated=now_s,
                    )
                )
                weight_changes[f"{env}|{board}|{stype}"] = {"from": 1.0, "to": weight, "status": status}

        # L2 总兜底：按 (env, stype) 跨板块汇总（board='全部'）
        l2: dict[tuple[str, str], list] = {}
        for (env, board, stype), items in groups.items():
            l2.setdefault((env, stype), []).extend(items)
        for (env, stype), items in l2.items():
            if stype in INDEPENDENT_TACTICS:
                continue  # 独立战法不参与终极进化下发
            _upsert_weight(env, "全部", stype, items, min_samples=0)

        # L1 板块级：真实板块（'全部' 与 morning_dim/tail_dim 维度组不在此层）
        for (env, board, stype), items in groups.items():
            if board == "全部" or board.startswith("morning_dim:") or board.startswith("tail_dim:") or stype in INDEPENDENT_TACTICS:
                continue
            _upsert_weight(env, board, stype, items, min_samples=MIN_SAMPLES)

        # 功能能力维度下发（morning_dim / tail_dim）：
        # 维度组在 groups 的 board 槽位（如 morning_dim:高开1-5% / tail_dim:价值潜伏），
        # 把维度权重写回 strategy_skill_weight（strategy_type=维度名, board='全部'），
        # 供选股侧 get_strategy_weight(..., 'morning_dim:xx'/'tail_dim:xx') 读取。
        # ⚠️ b19 重构(8-28 晚)曾丢失此环——morning_dim 权重自 8-28 20:36 起冻结不再更新；
        # 本次(8-29)恢复并新增 tail 维度（D6①）。维度样本 < MIN_SAMPLES 时 _status_for 判"观察"。
        for (env, board, stype), items in groups.items():
            if board.startswith("morning_dim:") or board.startswith("tail_dim:"):
                _upsert_weight(env, "全部", board, items, min_samples=0)

        # 清理独立战法的历史权重行（独立后不再有进化权重，残留行会误导展示）
        try:
            from sqlalchemy import delete as _delete

            db.execute(
                _delete(StrategySkillWeight).where(
                    StrategySkillWeight.strategy_type.in_(list(INDEPENDENT_TACTICS))
                )
            )
        except Exception:  # noqa: BLE001
            pass

        # 5. 记录本轮（evolution_round；幂等：同交易日已建轮次则更新，round_no = max+1 防并发冲突）
        filled = db.execute(
            select(func.count(StrategyEvolution.id)).where(StrategyEvolution.pct_3d.isnot(None))
        ).scalar()
        summary_out = {
            st: {
                "name": _strategy_cn(st),
                "n": v["n"],
                "win_rate_3d": round(v["wins"] / v["n"] * 100, 1) if v["n"] else 0,
                "hit_rate_3d": round(v["hits"] / v["n"] * 100, 1) if v["n"] else 0,
                "avg_3d": round(v["avg3"] / v["n"], 2) if v["n"] else 0,
            }
            for st, v in strategy_summary.items()
        }
        strong = [st for st, v in summary_out.items() if v["win_rate_3d"] >= 55 and v["hit_rate_3d"] >= 40]
        note = (
            f"本轮 {today}：样本 {filled}，技能分布 {json.dumps(skill_stats, ensure_ascii=False)}"
            + (f"，强化策略：{', '.join(_strategy_cn(s) for s in strong)}" if strong else "，暂无强化策略")
            + ("，权重已下发下一轮选股" if weight_changes else "，权重无变化")
        )
        # 幂等：同交易日已建轮次则更新（21:00 兜底与 20:05 主任务同日重跑不重复建）；
        # round_no 用 max+1 而非 count+1（删除过记录后 count 会复用编号，且并发下唯一约束冲突）
        exist_round = db.execute(
            select(EvolutionRound).where(EvolutionRound.trade_date == today)
        ).scalar_one_or_none()
        max_round = db.execute(select(func.max(EvolutionRound.round_no))).scalar() or 0
        round_no = exist_round.round_no if exist_round else (max_round + 1)
        round_fields = dict(
            environment="震荡",
            total_records=db.execute(select(func.count(StrategyEvolution.id))).scalar() or 0,
            filled_records=filled,
            skill_stats=json.dumps(skill_stats, ensure_ascii=False),
            strategy_summary=json.dumps(summary_out, ensure_ascii=False),
            weight_changes=json.dumps(weight_changes, ensure_ascii=False),
            note=note, created_at=now_s,
        )
        if exist_round:
            for k, v in round_fields.items():
                setattr(exist_round, k, v)
        else:
            db.add(EvolutionRound(round_no=round_no, trade_date=today, **round_fields))
        db.commit()
        logger.info("策略进化中枢：第 %d 轮完成（%s），%d 个技能，%d 个权重下发",
                    round_no, today, len(groups), len(weight_changes))
        return {
            "round": round_no, "records": filled, "skills": len(groups),
            "weight_changes": len(weight_changes), "note": note,
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("策略进化中枢失败: %s", exc)
        return {"round": 0, "error": str(exc)}
    finally:
        db.close()


def get_master_dashboard() -> dict:
    """策略中枢仪表盘：终极策略 + 权重下发 + 进化轮次。"""
    from app.models.master_strategy import EvolutionRound, MasterStrategy, StrategySkillWeight

    db = SessionLocal()
    try:
        masters = db.execute(
            select(MasterStrategy).order_by(MasterStrategy.sample_count.desc()).limit(80)
        ).scalars().all()
        weights = db.execute(
            select(StrategySkillWeight).order_by(StrategySkillWeight.status.desc(), StrategySkillWeight.sample_count.desc())
        ).scalars().all()
        rounds = db.execute(
            select(EvolutionRound).order_by(EvolutionRound.round_no.desc()).limit(10)
        ).scalars().all()
        return {
            "master_strategies": [
                {
                    "environment": m.environment, "board": m.board,
                    "strategy_type": m.strategy_type,
                    "strategy_name": _strategy_cn(m.strategy_type),
                    "horizon": _horizon_label(m.strategy_type),  # 周期标签（短线/波段/长线）
                    "sample_count": m.sample_count,
                    "win_rate_1d": m.win_rate_1d, "win_rate_3d": m.win_rate_3d,
                    "hit_rate_3d": m.hit_rate_3d, "avg_3d": m.avg_3d, "avg_5d": m.avg_5d,
                    "status": m.status, "weight": m.weight, "advice": m.advice,
                    "last_updated": m.last_updated,
                }
                for m in masters
            ],
            "skill_weights": [
                {
                    "environment": w.environment, "strategy_type": w.strategy_type,
                    "strategy_name": _strategy_cn(w.strategy_type),
                    "horizon": _horizon_label(w.strategy_type),
                    "weight": w.weight, "status": w.status,
                    "sample_count": w.sample_count, "win_rate_3d": w.win_rate_3d,
                    "updated_round": w.updated_round, "last_updated": w.last_updated,
                }
                for w in weights
            ],
            "rounds": [
                {
                    "round_no": r.round_no, "trade_date": r.trade_date,
                    "environment": r.environment,
                    "total_records": r.total_records, "filled_records": r.filled_records,
                    "skill_stats": json.loads(r.skill_stats or "{}"),
                    "strategy_summary": json.loads(r.strategy_summary or "{}"),
                    "weight_changes": json.loads(r.weight_changes or "{}"),
                    "note": r.note, "created_at": r.created_at,
                }
                for r in rounds
            ],
            "goal_progress": _goal_progress(db),
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
        }
    finally:
        db.close()


def _goal_progress(db) -> dict:
    """胜率达标进度：整体 3 日胜率/达标率 vs 达标线（胜率≥55% + 达标率≥40%）。"""
    from app.models.evolution import StrategyEvolution

    try:
        rows = db.execute(
            select(StrategyEvolution).where(StrategyEvolution.pct_3d.isnot(None))
        ).scalars().all()
        if not rows:
            return {"samples": 0, "win_rate_3d": None, "hit_rate_3d": None,
                    "target_win": 55.0, "target_hit": 40.0, "gap_win": None, "gap_hit": None, "status": "积累中"}
        n = len(rows)
        wins = sum(1 for r in rows if (r.pct_3d or 0) > 0)
        hits = sum(1 for r in rows if (r.pct_3d or 0) >= HIT_3D_THRESHOLD)
        wr = round(wins / n * 100, 1)
        hr = round(hits / n * 100, 1)
        # 达标线：胜率 55% / 达标率 40%
        target_w, target_h = 55.0, 40.0
        gap_w = round(target_w - wr, 1)
        gap_h = round(target_h - hr, 1)
        if wr >= target_w and hr >= target_h:
            status = "达标"
        elif wr >= 45 and hr >= 25:
            status = "接近达标"
        else:
            status = "待提升"
        return {
            "samples": n, "win_rate_3d": wr, "hit_rate_3d": hr,
            "target_win": target_w, "target_hit": target_h,
            "gap_win": gap_w, "gap_hit": gap_h, "status": status,
        }
    except Exception:  # noqa: BLE001
        return {"samples": 0, "win_rate_3d": None, "hit_rate_3d": None,
                "target_win": 55.0, "target_hit": 40.0, "gap_win": None, "gap_hit": None, "status": "积累中"}


def get_strategy_weight(environment: str = "全部", strategy_type: str = "", board: str = "全部") -> float:
    """选股功能读取权重：当前环境×板块下该策略的加成权重（默认 1.0）。

    这是闭环的"返回机制"——各选股功能选股时调用此函数获取权重，
    对候选分数进行加权（强化>1 加分，淘汰<1 减分）。

    两级架构回退链（2026-08-28，b18）：
    (env, board, stype) 板块级 → (env, 全部, stype) L2总兜底 → (全部, board, stype)
    → (全部, 全部, stype) → 该策略任意记录（样本最多） → 1.0
    morning 能力维度（strategy_type='morning_dim:xx'）在 board='全部' 层读取。
    """
    if not strategy_type:
        return 1.0
    if strategy_type in INDEPENDENT_TACTICS:
        return 1.0  # 独立战法（微龙/A杀反抽）：不参与终极进化，权重恒中性
    from app.models.master_strategy import StrategySkillWeight

    db = SessionLocal()
    try:
        for env_try, board_try in (
            (environment, board),
            (environment, "全部"),
            ("全部", board),
            ("全部", "全部"),
        ):
            row = db.execute(
                select(StrategySkillWeight).where(
                    StrategySkillWeight.environment == env_try,
                    StrategySkillWeight.board == board_try,
                    StrategySkillWeight.strategy_type == strategy_type,
                )
            ).scalar_one_or_none()
            if row is not None:
                return row.weight or 1.0
        # 再回退：该策略任意记录（样本最多）——环境切换（牛/熊/震荡）时仍能读到权重
        row3 = (
            db.execute(
                select(StrategySkillWeight)
                .where(StrategySkillWeight.strategy_type == strategy_type)
                .order_by(StrategySkillWeight.sample_count.desc())
                .limit(1)
            )
            .scalar_one_or_none()
        )
        return (row3.weight or 1.0) if row3 is not None else 1.0
    finally:
        db.close()


def apply_evolution_weight(items: list[dict], strategy_type: str,
                           score_key: str = "score",
                           allow_elimination: bool = True,
                           board: str = "全部",
                           board_key: str | None = None) -> list[dict]:
    """选股功能统一接入中枢权重：按当前环境×板块读取权重，淘汰（<0.5）剔除整组，其余加权排序。

    items: 候选列表（dict）；score_key: 加权目标分数字段。
    board: 统一板块（默认 '全部' = L2 总兜底）；board_key: 若给出，则每只按 item[board_key]
    作为板块名逐只取权重（L1 板块级；调用方需先给 item 填充 board 字段），无则回退链。
    allow_elimination=False（独立功能，如早盘宝/尾盘宝）：权重<0.5 不剔除整组，且兜底为 1.0，
    避免独立功能被 master 历史胜率淘汰误伤——早盘宝/尾盘宝等依托自身竞价/盘面数据挑股，
    不该因 master 中枢对某策略的通用淘汰判罚（尤其早期样本拖累）而整体消失。
    返回加权后的列表（原地修改 items；统一权重淘汰时返回空列表）。
    这是闭环"返回机制"的统一入口——早盘宝/尾盘宝/选股器等全部经此加权。
    """
    from app.services.market_environment_service import get_market_environment

    env = "全部"
    try:
        env = get_market_environment().get("env", "全部")
    except Exception:  # noqa: BLE001
        pass
    if not items:
        return items

    def _apply_one(it: dict, w: float) -> None:
        it["weight"] = w
        if score_key in it and it.get(score_key) is not None:
            it[score_key] = round(float(it.get(score_key) or 0) * w, 1)

    if board_key:
        # L1 板块级：每只按自身板块取权重（回退链内部处理），不做整组淘汰
        for it in items:
            bd = str(it.get(board_key) or "全部")
            w = get_strategy_weight(environment=env, strategy_type=strategy_type, board=bd)
            if w < 0.5 and not allow_elimination:
                w = 1.0
            _apply_one(it, w)
        items.sort(key=lambda x: -(x.get(score_key) or 0))
        return items

    w = get_strategy_weight(environment=env, strategy_type=strategy_type, board=board)
    if w < 0.5:
        if not allow_elimination:
            w = 1.0  # 独立功能：不因 master 淘汰判罚而消失，兜底正常权重
        else:
            items[:] = []
            return items
    for it in items:
        _apply_one(it, w)
    items.sort(key=lambda x: -(x.get(score_key) or 0))
    return items


# 终极策略建仓三档（由状态/权重映射）：强化且权重≥1.3→重仓；稳定→分批；观察→开始建仓
_POSITION_PLAN = {
    "强化": ("重仓", lambda w: w >= 1.3),
    "稳定": ("分批建仓", lambda w: True),
    "观察": ("开始建仓", lambda w: True),
}
_INVALID = ("淘汰", "观察")  # 不作为建仓候选的状态基线


def _position_plan_for(status: str, weight: float) -> str:
    """由策略状态/权重映射建仓档位（开始/分批/重仓）。"""
    status = status or "观察"
    if status == "强化" and weight >= 1.3:
        return "重仓"
    if status == "强化":
        return "分批建仓"
    if status == "稳定":
        return "分批建仓"
    return "开始建仓"


def get_ultimate_strategy_plan(environment: str = "") -> dict:
    """终极策略建议（复盘单独展示）：全体策略之上的建仓/布局 + 收益推算 + 长短周期分类。

    数据源 = strategy_skill_weight（**策略级权重**，全体策略之上的终极权重：morning/tail/
    screener_xxx/industry/build_candidate/microdragon），按当前环境读取。
    - 按 horizon（短线/波段/长线）分类，筛选 强化/稳定/观察 的推荐策略
    - 每策略给建仓档位（开始/分批/重仓）、建议仓位（由权重映射）、收益推算（历史 avg 估）
    - tooltip：终极策略进化程度（进化状态总览），向"胜率达标"靠近。

    返回 {"horizons": [{key,label,items}], "evol_status": {...}}
    """
    from app.services.trading_style import HORIZON_META, horizon_of

    from app.models.master_strategy import StrategySkillWeight

    db = SessionLocal()
    try:
        env = environment
        if not env:
            try:
                from app.services.market_environment_service import get_market_environment

                env = get_market_environment().get("env", "全部")
            except Exception:  # noqa: BLE001
                env = "全部"
        # 汇总策略级权重（L2 总兜底层 board='全部'，即"全体策略之上"）：优先当前环境，其他环境补充显示
        # 排除 morning_dim/tail_dim 维度与独立战法（微龙/A杀反抽不参与终极进化）
        all_rows = db.execute(
            select(StrategySkillWeight).where(
                ~StrategySkillWeight.strategy_type.like("morning_dim:%"),
                ~StrategySkillWeight.strategy_type.like("tail_dim:%"),
                StrategySkillWeight.board == "全部",
                StrategySkillWeight.strategy_type.notin_(list(INDEPENDENT_TACTICS)),
            )
        ).scalars().all()
        # 每策略取一条：优先当前环境，其次任意
        best: dict[str, StrategySkillWeight] = {}
        for r in all_rows:
            st = r.strategy_type
            if st not in best:
                best[st] = r
            elif r.environment == env and best[st].environment != env:
                best[st] = r  # 当前环境优先
        rows = list(best.values())

        # 板块级达标组合（2026-08-28 定义落实）：终极策略 = 汇总所有板块独立进化(L1)中
        # 胜率达标(强化/稳定)的板块×策略组合。从 master_strategy 取 L1 达标行（board 非'全部'、
        # 非 morning_dim/tail_dim、非独立战法），挂到对应策略的 qualifiers 供展示/复盘。
        from app.models.master_strategy import MasterStrategy

        qual_rows = db.execute(
            select(MasterStrategy).where(
                MasterStrategy.status.in_(["强化", "稳定"]),
                MasterStrategy.board != "全部",
                ~MasterStrategy.board.like("morning_dim:%"),
                ~MasterStrategy.board.like("tail_dim:%"),
                MasterStrategy.strategy_type.notin_(list(INDEPENDENT_TACTICS)),
            )
        ).scalars().all()
        qual_by_st: dict[str, list[dict]] = {}
        for m in qual_rows:
            q = {
                "board": m.board,
                "status": m.status,
                "weight": m.weight,
                "win_rate_3d": m.win_rate_3d,
                "hit_rate_3d": m.hit_rate_3d,
                "sample_count": m.sample_count,
                "position_plan": _position_plan_for(m.status, m.weight or 1.0),
                "position_hint": _position_hint(_position_plan_for(m.status, m.weight or 1.0), m.weight or 1.0),
                "realized": _realized_winrates(db, m.strategy_type, board=m.board),  # 板块级建仓真实胜率验证
            }
            qual_by_st.setdefault(m.strategy_type, []).append(q)
        for lst in qual_by_st.values():
            lst.sort(key=lambda x: -(x["win_rate_3d"] or 0))

        # 按 horizon 分组
        by_horizon: dict[str, list[dict]] = {}
        for m in rows:
            h = horizon_of(m.strategy_type)
            if h not in by_horizon:
                by_horizon[h] = []
            position_plan = _position_plan_for(m.status, m.weight or 1.0)
            est_return = None
            if m.win_rate_3d is not None:
                est_return = {"window": "3日", "win_rate": m.win_rate_3d, "samples": m.sample_count}
            by_horizon[h].append({
                "strategy_type": m.strategy_type,
                "name": _strategy_cn(m.strategy_type),
                "horizon": h,
                "horizon_label": HORIZON_META.get(h, {}).get("label", ""),
                "environment": m.environment,
                "status": m.status,
                "weight": m.weight,
                "win_rate_3d": m.win_rate_3d,
                "sample_count": m.sample_count,
                "position_plan": position_plan,
                "position_hint": _position_hint(position_plan, m.weight or 1.0),
                "est_return": est_return,
                "qualifiers": qual_by_st.get(m.strategy_type, []),  # 板块级达标组合（L1 汇总）
                "perf": _perf_metrics(db, m.strategy_type),  # empyrical 绩效核验（sharpe/回撤/calmar）
                "realized": _realized_winrates(db, m.strategy_type),  # 建仓真实胜率验证（1/3/5日）
            })

        horizons = []
        for h in ["short", "short_mid", "mid", "mid_long", "long"]:
            if h in by_horizon:
                items = by_horizon[h]
                items.sort(key=lambda x: -(x["weight"] or 1.0))
                horizons.append({
                    "key": h,
                    "label": HORIZON_META.get(h, {}).get("label", ""),
                    "items": items,
                })
        evol_status = _goal_progress(db)
        return {"horizons": horizons, "evol_status": evol_status}
    finally:
        db.close()


def _realized_winrates(db, strategy_type: str, board: str | None = None) -> dict | None:
    """建仓真实胜率验证（2026-08-28 D6② 闭环）：终极策略建议建仓后，该策略（可限定板块）
    已回填的真实 1/3/5 日胜率/均收益——用真实数据验证建议质量，而非模拟。

    board 为 None 时统计全板块（策略级）；给定板块时按个股所属板块过滤（板块级组合验证）。
    """
    try:
        from app.models.evolution import StrategyEvolution

        rows = db.execute(
            select(StrategyEvolution).where(StrategyEvolution.strategy_type == strategy_type)
        ).scalars().all()
        filled = []
        for r in rows:
            if r.pct_1d is None and r.pct_3d is None and r.pct_5d is None:
                continue
            if board is not None:
                # 按板块过滤（与 run_evolution_round 分组口径一致）
                if strategy_type == "industry":
                    try:
                        bd = json.loads(r.factors or "{}").get("industry", "全部")
                    except Exception:  # noqa: BLE001
                        bd = "全部"
                elif strategy_type == "morning":
                    dims = {}
                    try:
                        dims = json.loads(r.factors or "{}").get("morning_dims", {})
                    except Exception:  # noqa: BLE001
                        dims = {}
                    bd = f"morning_dim:{list(dims.keys())[0]}" if dims else "全部"
                else:
                    bd = _board_of(db, r.ts_code)
                if bd != board:
                    continue
            filled.append(r)
        if len(filled) < 5:
            return None

        def _stat(field: str) -> tuple[float | None, float | None, int]:
            sub = [r for r in filled if getattr(r, field, None) is not None]
            if len(sub) < 5:
                return None, None, 0
            w = round(sum(1 for r in sub if (getattr(r, field) or 0) > 0) / len(sub) * 100, 1)
            a = round(sum((getattr(r, field) or 0) for r in sub) / len(sub), 2)
            return w, a, len(sub)

        w1, a1, n1 = _stat("pct_1d")
        w3, a3, n3 = _stat("pct_3d")
        w5, a5, n5 = _stat("pct_5d")
        return {
            "samples": len(filled),
            "win_1d": w1, "avg_1d": a1, "n_1d": n1,
            "win_3d": w3, "avg_3d": a3, "n_3d": n3,
            "win_5d": w5, "avg_5d": a5, "n_5d": n5,
        }
    except Exception:  # noqa: BLE001
        return None


def _position_hint(plan: str, weight: float) -> str:
    """建仓档位 → 人话提示。"""
    hints = {
        "重仓": f"终极策略强化(权重{weight})，可重仓布局，分批确认",
        "分批建仓": f"终极策略有效(权重{weight})，分批建仓，破位止损",
        "开始建仓": f"终极策略初步确认(权重{weight})，开始建仓，轻仓试探",
    }
    return hints.get(plan, "观察，待策略进化确认")


def _perf_metrics(db, strategy_type: str) -> dict | None:
    """empyrical 绩效核验（2026-08-28）：用策略已回填的 1 日收益样本序列计算
    sharpe/sortino/最大回撤/calmar——终极策略"神级"不只靠胜率，多维风险调整验证。

    语义：策略样本的日收益序列（选股日收益跨样本近似），样本<10 返回 None。
    """
    try:
        import empyrical as ep
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    try:
        from app.models.evolution import StrategyEvolution

        rows = db.execute(
            select(StrategyEvolution).where(
                StrategyEvolution.strategy_type == strategy_type,
                StrategyEvolution.pct_1d.isnot(None),
            )
        ).scalars().all()
        rets = [(r.pct_1d or 0) / 100.0 for r in rows]
        if len(rets) < 10:
            return None
        arr = np.array(rets, dtype=float)
        if float(np.std(arr)) <= 0:
            return None
        return {
            "samples": len(rets),
            "sharpe": round(float(ep.sharpe_ratio(arr)), 2),
            "sortino": round(float(ep.sortino_ratio(arr)), 2),
            "max_drawdown": round(float(ep.max_drawdown(arr)), 3),
            "calmar": round(float(ep.calmar_ratio(arr)), 2) if float(ep.annual_return(arr)) != 0 else None,
            "annual_return": round(float(ep.annual_return(arr)) * 100, 1),
        }
    except Exception:  # noqa: BLE001
        return None
