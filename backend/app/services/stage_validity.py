# -*- coding: utf-8 -*-
r"""阶段有效性标注（老大 2026-11-26 拍板「加」）。

**问题**：screener 类策略在「冰点/退潮」阶段选出来的票历史胜率极低（价值精选在冰点 24.4%），
但界面上它们的排名/评分看起来一样「权威」⇒ 容易把噪音当信号。

**本模块不改选股逻辑、不加闸门**，只回答一个问题：
> 某策略在「某情绪阶段」的历史表现如何？（给人看的标注）

**口径（写死，避免再出现第二种算法）**：
- 数据源：`strategy_evolution`（实盘记录，与三线仪表盘同源），按 `trade_date` 过滤
- 阶段：该记录落库时的 `emotion_phase`（历史真值，不是事后回填）
- 指标：`pct_5d` 非空样本的**胜率**（>0 占比）与**均收益**
- 判据（2026-11-26 二次校正，**故意不做「全员低效」的伪分档**）：
  - **阶段级**：该阶段全部策略的平均胜率 <40% 或 平均收益 <−2% ⇒ 输出「本阶段整体不宜出手」的警示
    （实测冰点期所有策略都负收益，若逐条判「低效」等于全红、没有信息量）
  - **策略级**：只在**绝对**很差时标 `警戒`（胜率 <20% 或 均收益 <−5%），其余显 `正常`
  - `样本不足`：n < 20（不下结论，防小样本误伤）
- 回溯窗口：默认最近 250 个交易日
"""
from __future__ import annotations

from sqlalchemy import text

from app.core.database import SessionLocal
from app.core.logging import get_logger

logger = get_logger("stage_validity", "calc")

PHASE_ORDER = ["冰点", "退潮", "震荡", "回暖", "高潮"]
MIN_SAMPLES = 20
_LABEL = {
    "morning": "早盘宝", "tail": "尾盘宝", "microdragon": "微龙战法",
    "screener_value_pick": "价值精选", "screener_quality_growth": "质优成长",
    "screener_pullback": "回踩低吸", "screener_breakout": "强势突破",
    "screener_trend_follow": "趋势跟随", "screener_bottom_reversal": "底部反转",
    "screener_oversold_bounce": "超跌反弹", "screener_momentum_mid": "中期动量",
    "industry": "行业精选", "build_candidate": "建仓候选",
}


def label_of(strategy_type: str) -> str:
    return _LABEL.get(strategy_type, strategy_type)


def _verdict(n: int, win_rate: float | None, avg_ret: float | None) -> str:
    if n < MIN_SAMPLES:
        return "样本不足"
    if win_rate is None or avg_ret is None:
        return "样本不足"
    if win_rate < 20.0 or avg_ret < -5.0:
        return "警戒"
    return "正常"


def phase_validity(phase: str | None = None, lookback_days: int = 250) -> dict:
    """返回「阶段 × 策略」的历史表现。phase=None ⇒ 返回全部阶段。"""
    db = SessionLocal()
    try:
        rows = db.execute(text(
            "SELECT emotion_phase, strategy_type, COUNT(*) AS n, "
            "       AVG(CASE WHEN pct_5d > 0 THEN 1.0 ELSE 0.0 END) AS win_rate, "
            "       AVG(pct_5d) AS avg_ret "
            "FROM strategy_evolution "
            "WHERE pct_5d IS NOT NULL AND emotion_phase IS NOT NULL "
            "  AND trade_date >= (SELECT IFNULL(MIN(trade_date), '1970-01-01') FROM ("
            "      SELECT DISTINCT trade_date FROM strategy_evolution "
            "      ORDER BY trade_date DESC LIMIT :lb)) "
            "GROUP BY emotion_phase, strategy_type"
        ), {"lb": lookback_days}).fetchall()
    finally:
        db.close()

    out: dict[str, list[dict]] = {}
    for ph, st, n, wr, ar in rows:
        if phase and ph != phase:
            continue
        item = {
            "strategy": st,
            "label": label_of(st),
            "n": int(n),
            "win_rate": round(float(wr) * 100, 1) if wr is not None else None,
            "avg_ret": round(float(ar), 2) if ar is not None else None,
            "verdict": _verdict(int(n), (float(wr) * 100) if wr is not None else None,
                                float(ar) if ar is not None else None),
        }
        out.setdefault(ph, []).append(item)

    for ph in out:
        out[ph].sort(key=lambda x: (x["verdict"] != "低效", -(x["win_rate"] or 0)))

    phases = [p for p in PHASE_ORDER if p in out] + [p for p in out if p not in PHASE_ORDER]

    # 阶段级统计（只算样本够的策略，避免小样本拉偏）
    phase_stats: dict[str, dict] = {}
    for ph in phases:
        items = [x for x in out[ph] if x["verdict"] != "样本不足" and x["win_rate"] is not None]
        if not items:
            phase_stats[ph] = {"n_strategies": 0, "avg_win_rate": None, "avg_ret": None, "warning": None}
            continue
        awr = round(sum(x["win_rate"] for x in items) / len(items), 1)
        ar = round(sum(x["avg_ret"] for x in items) / len(items), 2)
        warn = None
        if awr < 40.0 or ar < -2.0:
            warn = (f"本阶段历史全策略平均胜率 {awr}%、均收益 {ar}% —— "
                    "该阶段的选股排名参考价值低，别把名次当信号")
        phase_stats[ph] = {"n_strategies": len(items), "avg_win_rate": awr,
                           "avg_ret": ar, "warning": warn}

    return {
        "current_phase": current_phase(),
        "phases": phases,
        "verdict_rule": "阶段警示=该阶段全策略平均胜率<40%或均收益<-2%；策略警戒=胜率<20%或均收益<-5%；样本<20不下结论",
        "min_samples": MIN_SAMPLES,
        "lookback_days": lookback_days,
        "phase_stats": phase_stats,
        "data": {p: out[p] for p in phases},
    }


def current_phase() -> str | None:
    """最新一日的情绪阶段（用于界面/战报标注「当前处于什么阶段」）。"""
    db = SessionLocal()
    try:
        r = db.execute(text(
            "SELECT emotion_phase FROM emotion_daily ORDER BY trade_date DESC LIMIT 1")).fetchone()
        return r[0] if r and r[0] else None
    finally:
        db.close()


def current_warnings() -> dict:
    """当前阶段的警示（战报/推送直接用这个）：阶段级警示 + 个别警戒策略。"""
    ph = current_phase()
    if not ph:
        return {"phase": None, "warning": None, "alerts": []}
    res = phase_validity(ph)
    st = res.get("phase_stats", {}).get(ph, {})
    alerts = [x for x in res.get("data", {}).get(ph, []) if x.get("verdict") == "警戒"]
    return {"phase": ph, "warning": st.get("warning"), "phase_stats": st, "alerts": alerts}
