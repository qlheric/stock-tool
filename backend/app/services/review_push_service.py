"""每日复盘推送服务：收盘后推送今日复盘（行情分析 / 预测 / 胜率判定点 / 建仓建议 / 明日操作计划）。

内容结构（全部复用现有服务，全 try/except 容错）：
1. 今日行情分析：指数涨跌 + 市场温度 + 涨跌分布
2. 预测：市场环境（牛/熊/震荡 + 理由）+ 赚钱效应趋势
3. 胜率判定点：策略抽样回测胜率 + 进化技能库真实胜率（能力验证）
4. 建仓建议：操作预判候选（⭐建议建仓/轻仓试探 + 质量分 + 逻辑）
5. 明日操作计划：环境仓位 + 强化技能侧重 + 建仓候选 + 执行清单
"""
import datetime as dt

from app.core.logging import get_logger

logger = get_logger("review_push", "calc")


def _overview_text() -> str:
    from app.services.market_service import get_overview

    ov = get_overview()
    indexes = {i["code"]: i for i in ov.get("indexes", [])}
    sh = indexes.get("sh000001") or {}
    cyb = indexes.get("sz399006") or {}
    b = ov.get("breadth", {})
    temp = ov.get("temperature", {})

    def _arrow(v):
        try:
            return "▲" if float(v) > 0 else "▼" if float(v) < 0 else "─"
        except (TypeError, ValueError):
            return "─"

    lines = [
        f"上证指数 {_fmt2(sh.get('close'))} {_arrow(sh.get('pct_chg'))} {sh.get('pct_chg', 0) or 0:+.2f}%",
        f"创业板指 {_fmt2(cyb.get('close'))} {_arrow(cyb.get('pct_chg'))} {cyb.get('pct_chg', 0) or 0:+.2f}%",
        f"涨跌家数 {b.get('up', 0)} 涨 / {b.get('down', 0)} 跌（涨停 {b.get('limit_up', 0)} / 跌停 {b.get('limit_down', 0)}）",
        f"市场温度 {temp.get('score', '--')}（{temp.get('level', '--')}）· 活跃度 {b.get('activity', '--')}",
    ]
    return "\n".join(lines)


def _fmt2(v) -> str:
    """数值保留 2 位小数。"""
    try:
        return f"{float(v):.2f}"
    except (TypeError, ValueError):
        return "--"


def _forecast_text() -> str:
    from app.services.market_environment_service import get_market_environment
    from app.services.money_effect_service import get_money_effect_trend
    from app.services.forecast_service import judge_market_guide

    lines = []
    env = "unknown"
    mult = 0.8
    try:
        env_data = get_market_environment()
        env = env_data.get("env", "unknown")
        mult = float(env_data.get("position_multiplier", 0.8))
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘预测-环境失败: %s", exc)
    # 用操作预判的大盘总纲（含仓位建议），更实用
    try:
        guide = judge_market_guide(env, mult)
        lines.append(f"市场环境：{guide['env']}（仓位乘数 {mult}）")
        lines.append(f"仓位建议：{guide['position_advice']}")
    except Exception:  # noqa: BLE001
        lines.append(f"市场环境：{env}（仓位乘数 {mult}）")
    try:
        me = get_money_effect_trend(days=5)
        if me and me.get("trend_3d") is not None:
            lines.append(f"赚钱效应：3日 {me.get('trend_3d'):+.2f} · 5日 {me.get('trend_5d'):+.2f} → {me.get('label', '')}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘预测-赚钱效应失败: %s", exc)
    return "\n".join(lines) if lines else "数据不足"


def _win_rate_text() -> str:
    """胜率判定点：各策略抽样回测胜率（样本池 3 只 × 近一年）。"""
    from app.services.report_service import _compute_strategy_stats

    lines = []
    try:
        stats = _compute_strategy_stats()
        for s in stats:
            if s.get("traded"):
                pf = s.get("avg_profit_factor") or 0
                pf_s = f"盈亏比 {pf:.2f}" if pf != 99 else "盈亏比极高"
                lines.append(
                    f"• {s['name']}：胜率 {s.get('avg_win_rate')}% | {pf_s} | 交易 {s.get('total_trades')} 笔"
                )
            else:
                lines.append(f"• {s['name']}：近期无信号，不做判定")
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘胜率-统计失败: %s", exc)
    if not lines:
        lines.append("胜率样本积累中，暂缺")
    # 判定说明
    lines.append("（胜率≥55% 为可用信号，40-55% 谨慎，<40% 回避）")
    return "\n".join(lines)


def _candidates_text() -> str:
    """建仓建议：操作预判候选（⭐建议建仓/轻仓试探 + 质量分 + 行业板块）。"""
    from app.services.forecast_service import build_forecast

    try:
        fc = build_forecast()
        cands = fc.get("candidates") or []
        build_list = [c for c in cands if c.get("build_position")]
        trial_list = [c for c in cands if c.get("operation") == "轻仓试探"]
        lines = []
        if build_list:
            lines.append("⭐ 建议建仓：")
            for c in build_list[:3]:
                board = c.get("board", "")
                score = c.get("build_score")
                logic = c.get("logic", [])
                logic_s = ""
                for l in logic:
                    if "历史回测" in l or "盈亏比" in l:
                        logic_s = l
                        break
                dd = c.get("data_date", "")
                date_s = f"({dd})" if dd and dd != dt.date.today().isoformat() else ""
                lines.append(
                    f"  {c['name']}（{c['symbol']}）[{c['source']}{date_s}]{'·' + board if board else ''}"
                    f" 质量分{score}"
                    + (f"\n    {logic_s}" if logic_s else "")
                )
        if trial_list:
            lines.append("💡 轻仓试探（1-2成）：")
            for c in trial_list[:3]:
                board = c.get("board", "")
                dd = c.get("data_date", "")
                date_s = f"({dd})" if dd and dd != dt.date.today().isoformat() else ""
                lines.append(
                    f"  {c['name']}（{c['symbol']}）[{c['source']}{date_s}]{'·' + board if board else ''} 质量分{c.get('build_score')}"
                )
        if not build_list and not trial_list:
            lines.append("无可候选建仓股票——宁缺毋滥，空仓等待。")
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘建仓建议失败: %s", exc)
        return "建仓建议生成失败"


_STRATEGY_CN = {
    "morning": "早盘宝",
    "tail": "尾盘宝",
    "industry": "行业精选",
    "microdragon": "微龙战法",
    "rebound": "A杀反抽",
    "build_candidate": "建仓候选",
    "screener_breakout": "强势突破",
    "screener_pullback": "回踩低吸",
    "screener_bottom_reversal": "底部反转",
    "screener_trend_follow": "趋势跟随",
    "screener_oversold_bounce": "超跌反弹",
}


def _strategy_cn(stype: str) -> str:
    return _STRATEGY_CN.get(stype, stype)


def _evolution_text() -> str:
    """🧬 进化技能摘要：真实技能库（环境×策略 胜率/达标率/样本），即胜率判定点的真实数据源。"""
    from app.services.evolution_service import get_evolution_dashboard

    lines = []
    try:
        dash = get_evolution_dashboard()
        skills = dash.get("skills") or []
        if not skills:
            lines.append("技能库积累中（样本≥10 提炼），当前暂无成熟技能")
            return "\n".join(lines)
        # 强化 > 稳定 优先展示（最多 6 条）
        strong = [s for s in skills if s.get("status") == "强化"]
        stable = [s for s in skills if s.get("status") == "稳定"]
        show = sorted(
            strong + stable,
            key=lambda s: (-(s.get("sample_count") or 0), -(s.get("win_rate_3d") or 0)),
        )[:6]
        if show:
            for s in show:
                env = s.get("environment") or "全部"
                st = _strategy_cn(s.get("strategy_type") or "")
                mark = "🔒" if s.get("status") == "强化" else "⚙"
                lines.append(
                    f"{mark} [{env}] {st}：胜率{s.get('win_rate_3d')}% / 达标率{s.get('hit_rate_3d')}%"
                    f" / 样本{s.get('sample_count')}"
                )
            lines.append("（强化=样本≥10 且胜率≥55%+达标≥40%，可重点复用）")
        else:
            lines.append("技能库积累中（样本≥10 提炼），当前暂无强化/稳定技能")
            # 顺带展示观察中样本最多的 2 条
            watch = sorted(skills, key=lambda s: -(s.get("sample_count") or 0))[:2]
            for s in watch:
                env = s.get("environment") or "全部"
                st = _strategy_cn(s.get("strategy_type") or "")
                lines.append(
                    f"⏳ [{env}] {st}：胜率{s.get('win_rate_3d')}% / 样本{s.get('sample_count')}（观察中）"
                )
        # 淘汰提示
        drops = [s for s in skills if s.get("status") == "淘汰"]
        if drops:
            drop_names = "、".join(
                _strategy_cn(s.get("strategy_type") or "") for s in drops[:3]
            )
            lines.append(f"⛔ 已淘汰：{drop_names}（胜率<40%，回避）")
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘进化技能失败: %s", exc)
        lines.append("技能库暂不可用")
    return "\n".join(lines) if lines else "技能库暂不可用"


def _tomorrow_plan_text() -> str:
    """明日操作计划：环境仓位 + 强化技能侧重 + 建仓候选 → 明日执行清单。"""
    from app.services.evolution_service import get_evolution_dashboard
    from app.services.forecast_service import build_forecast, judge_market_guide
    from app.services.market_environment_service import get_market_environment

    lines = []
    # 1) 环境与仓位
    try:
        env_data = get_market_environment()
        env = env_data.get("env", "unknown")
        mult = float(env_data.get("position_multiplier", 0.8))
        guide = judge_market_guide(env, mult)
        lines.append(f"环境 {guide['env']}（仓位乘数 {mult}）→ {guide['position_advice']}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘明日计划-环境失败: %s", exc)
        lines.append("环境数据未就绪，明日开盘前以早盘宝提示为准")
    # 2) 强化技能侧重
    try:
        dash = get_evolution_dashboard()
        strong = [s for s in (dash.get("skills") or []) if s.get("status") == "强化"]
        if strong:
            names = "、".join(
                _strategy_cn(s.get("strategy_type") or "")
                for s in sorted(strong, key=lambda x: -(x.get("sample_count") or 0))[:3]
            )
            lines.append(f"侧重策略：{names}（历史胜率验证有效）")
        else:
            lines.append("侧重策略：技能库积累中，暂按标准纪律执行")
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘明日计划-技能失败: %s", exc)
    # 3) 建仓候选提示
    try:
        fc = build_forecast()
        cands = fc.get("candidates") or []
        n_build = sum(1 for c in cands if c.get("build_position"))
        n_trial = sum(1 for c in cands if c.get("operation") == "轻仓试探")
        if n_build or n_trial:
            lines.append(f"建仓候选 {n_build} 只建议 / {n_trial} 只轻仓试探，开盘验证后按纪律执行")
        else:
            lines.append("无可候选建仓——明日宁缺毋滥，先看大盘与早盘宝")
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘明日计划-候选失败: %s", exc)
    # 4) 执行清单
    lines.append("执行：早盘9:26看早盘宝 → 盘中盯持仓止损 → 尾盘14:30看尾盘宝")
    return "\n".join(lines)


def _goal_progress_text() -> str:
    """达标进度：年度收益目标（80% 达标 / 60% 及格 / >=50% 起步）+ 策略胜率达标（整体口径）。

    阈值**不在此硬编码**：胜率/达标率达标线一律取自 `goal_progress` 返回体
    （其真源 = `trading_style.EVOLUTION_TARGETS`），并原样渲染 `caliber_note` 口径标注，
    避免复盘推送与仪表盘/三线判据 v2 各说各话（2026-10-02 口径分叉台账 D3）。
    """
    lines = []
    # 1) 年度收益（模拟盘：资金基准 + 当年已实现 + 浮动盈亏）
    try:
        from app.services.risk_service import current_equity

        eq = current_equity()
        ytd = eq.get("ytd_pct")
        if ytd is not None:
            if ytd >= 80:
                mark = "🎯 已达标"
            elif ytd >= 60:
                mark = "✅ 已及格"
            elif ytd >= 50:
                mark = "⏳ 过及格线"
            else:
                mark = "🚧 未达标"
            lines.append(
                f"年度收益 {ytd:+.2f}%（目标 80% 达标 / 60% 及格 / ≥50% 起步）{mark}"
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘达标-年度收益失败: %s", exc)
    # 2) 策略胜率达标（整体口径：达标线取自 goal_progress，真源 = trading_style.EVOLUTION_TARGETS）
    try:
        from app.services.master_strategy_service import get_master_dashboard

        gp = (get_master_dashboard() or {}).get("goal_progress") or {}
        n = gp.get("samples") or 0
        if n <= 0:
            lines.append("策略胜率：样本积累中（需后续交易日回填 1/3/5 日涨跌）")
        else:
            wr = gp.get("win_rate_3d")
            hr = gp.get("hit_rate_3d")
            gw = gp.get("gap_win")
            gh = gp.get("gap_hit")
            status = gp.get("status", "")
            tw = gp.get("target_win")
            th = gp.get("target_hit")
            gap_s = f"，还差 {gw:+.1f}%/{gh:+.1f}%" if gw is not None else ""
            lines.append(
                f"策略胜率 {wr}% / 达标率 {hr}%（样本{n}，目标 {tw:g}%/{th:g}%）{gap_s}→ {status}"
            )
            # 口径标注：有则原样透出，不给读者猜这条线属于哪套口径
            note = gp.get("caliber_note")
            if note:
                lines.append(f"口径标注（{gp.get('caliber', '')}）：{note}")
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘达标-策略胜率失败: %s", exc)
    return "\n".join(lines) if lines else "达标数据暂缺"


def build_review_text() -> str:
    """生成完整复盘推送文本（行情 / 预测 / 胜率判定点 / 建仓建议 / 明日操作计划）。"""
    today = dt.date.today().isoformat()
    parts = [
        f"📋 每日复盘 {today}",
        "",
        "【1️⃣ 今日行情】",
        _overview_text(),
        "",
        "【2️⃣ 后市预测】",
        _forecast_text(),
        "",
        "【3️⃣ 胜率判定点】",
        "【🧬 进化技能·真实数据】",
        _evolution_text(),
        "",
        "【📊 抽样回测参考】",
        _win_rate_text(),
        "",
        "【🛡 终极策略】",
        _hybrid_decision_text(),
        "",
        _ultimate_strategy_text(),
        "",
        "【4️⃣ 建仓建议】",
        _candidates_text(),
        "",
        "【5️⃣ 明日操作计划】",
        _tomorrow_plan_text(),
        "",
        "【6️⃣ 达标进度】",
        _goal_progress_text(),
        "",
        "⚠ 工具辅助研判，不构成投资建议。执行请按纪律：止损优先、宁缺毋滥。",
    ]
    return "\n".join(parts)


def _hybrid_decision_text() -> str:
    """终极策略·今日决策（混合动态策略四层，2026-09-22 新增）：环境闸门 + 出手/空仓 + 组合规模。"""
    try:
        from app.services.ultimate_strategy_service import get_ultimate_strategy

        data = get_ultimate_strategy()
        d = data.get("decision") or {}
        p = data.get("portfolio") or {}
        e = data.get("execution") or {}
        if not d.get("date"):
            return "🎯 今日决策：数据积累中，暂缺"
        lines = ["🎯 今日决策（混合动态）"]
        env = d.get("env") or "未知"
        action = d.get("action") or "待定"
        level = d.get("position_level") or ""
        lines.append(f"  📍 {d['date']} 环境={env} → {action}（{level}）")
        if p.get("total_picks"):
            blocked = [pk for pk in e.get("picks", []) if pk.get("limit_ok") is False]
            detail = f"{p['strategy_count']} 策略 {p['total_picks']} 只"
            if blocked:
                detail += f"；涨停封板 {len(blocked)} 只买不进"
            lines.append(f"  （若出手：{detail}）")
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘-今日决策失败: %s", exc)
        return "🎯 今日决策：生成失败"


def _ultimate_strategy_text() -> str:
    """终极策略建议（全体策略之上，复盘单独展示）：建仓/布局 + 收益推算 + 长短周期分类。"""
    try:
        from app.services.master_strategy_service import get_ultimate_strategy_plan

        plan = get_ultimate_strategy_plan()
        horizons = plan.get("horizons") or []
        if not horizons:
            return "终极策略数据积累中，暂缺"
        lines = []
        # 终极策略 = 所有板块独立进化(L1)中胜率达标策略的汇总（2026-08-28 定义）
        total_q = sum(len(it.get("qualifiers") or []) for h in horizons for it in (h.get("items") or []))
        if total_q:
            lines.append(f"🎯 终极策略·达标板块组合汇总（{total_q} 个板块×策略达标）")
        for h in horizons:
            items = h.get("items") or []
            if not items:
                continue
            lines.append(f"【{h['label']}】")
            for it in items[:3]:  # 每个周期最多展示前3
                pos = it.get("position_plan", "观察")
                icon = {"重仓": "🔥", "分批建仓": "⭐", "开始建仓": "👀"}.get(pos, "🕵")
                est = it.get("est_return")
                est_s = f" 3日胜率{est['win_rate']}%" if est else ""
                perf = it.get("perf") or {}
                perf_s = ""
                if perf.get("sharpe") is not None:
                    perf_s = f" [夏普{perf['sharpe']} 回撤{perf.get('max_drawdown')} 年化{perf.get('annual_return')}%]"
                rl = it.get("realized") or {}
                rl_s = ""
                if rl.get("win_3d") is not None:
                    rl_s = (f" ✅建仓验证 1日{rl.get('win_1d')}%/3日{rl['win_3d']}%/5日{rl.get('win_5d')}%"
                            f" (n={rl['samples']})")
                lines.append(
                    f"  {icon} {it['name']}({it['strategy_type']})【{pos}】"
                    f" {it.get('status','')} 权重{it.get('weight')}{est_s}{perf_s}{rl_s}"
                )
                if it.get("position_hint"):
                    lines.append(f"    {it['position_hint']}")
                for q in (it.get("qualifiers") or [])[:2]:  # 达标板块组合（终极策略的核心构成）
                    qr = q.get("realized") or {}
                    qr_s = f" 验证3日{qr['win_3d']}%" if qr.get("win_3d") is not None else ""
                    lines.append(
                        f"    · {q['board']}【{q['position_plan']}】{q['status']}"
                        f" 胜率{q['win_rate_3d']}% n={q['sample_count']}{qr_s}"
                    )
        ev = plan.get("evol_status") or {}
        if ev.get("status"):
            lines.append("")
            lines.append(f"🎯 终极策略进化：{ev['status']}（3日胜率 {ev.get('win_rate_3d')}% / 达标率 {ev.get('hit_rate_3d')}%），"
                         f"距达标(胜率≥55%)还差 {ev.get('gap_win')}pt，靠进化不断提高")
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        logger.warning("复盘-终极策略建议失败: %s", exc)
        return "终极策略建议生成失败"


def push_daily_review() -> dict:
    """推送每日复盘（15:30 调度调用）。"""
    from app.services.push_service import push_message

    text = build_review_text()
    return push_message("每日复盘 " + dt.date.today().isoformat(), text)
