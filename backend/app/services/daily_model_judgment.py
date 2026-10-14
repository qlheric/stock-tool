# -*- coding: utf-8 -*-
"""每天盘后模型判断（第五步：嫁接高等模型每天实时改进化策略）。

流程：组装当天数据快照（选股/预告方向/新闻发酵/情绪）→ 喂 claude + gpt 双模型
→ 模型给出「选股目标 + 选股逻辑 + 风险提示」→ 落库 model_judgment（供前端展示 + 审计）。

铁律：模型判断是参考信号，不是交易指令；point-in-time 只用当天已披露数据。
"""
from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy import text

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.model_judgment import ModelJudgment
from app.services.llm_service import ask_both

logger = get_logger("daily_model_judgment", "calc")


def _today_snapshot(db) -> str:
    """组装当天数据快照（文本，喂模型）。只用当天已披露数据（point-in-time）。"""
    parts = []

    # 1. 业绩预告方向（近 3 天）
    fc = db.execute(text(
        "SELECT type, COUNT(*) FROM financial_forecast "
        "WHERE ann_date >= date('now','-3 day') GROUP BY type ORDER BY COUNT(*) DESC"
    )).fetchall()
    if fc:
        parts.append("【业绩预告方向】" + "，".join(f"{t}{c}家" for t, c in fc))

    # 2. 当天选股
    morning = db.execute(text(
        "SELECT COUNT(*) FROM morning_pick WHERE pick_date=(SELECT MAX(pick_date) FROM morning_pick)")).scalar() or 0
    tail = db.execute(text(
        "SELECT COUNT(*) FROM tail_pick WHERE pick_date=(SELECT MAX(pick_date) FROM tail_pick)")).scalar() or 0
    parts.append(f"【当天选股】早盘宝 {morning} 只、盘尾宝 {tail} 只")

    # 3. 新闻发酵（近 1 天快讯 top）
    news = db.execute(text(
        "SELECT title FROM news_flash WHERE publish_time >= datetime('now','-1 day') "
        "ORDER BY publish_time DESC LIMIT 8")).fetchall()
    if news:
        parts.append("【新闻发酵】" + "；".join(n[0] for n in news))

    # 4. 情绪（最新情绪分）
    emo = db.execute(text(
        "SELECT emotion_score FROM emotion_daily ORDER BY trade_date DESC LIMIT 1")).scalar()
    if emo is not None:
        parts.append(f"【情绪温度】{emo}")

    return "\n".join(parts)


def build_prompt(snapshot: str) -> str:
    """拼提示词：要求模型输出 JSON（选股目标/逻辑/风险）。"""
    return (
        "你是 A 股选股参谋。以下是今天收盘后的数据快照（point-in-time，只用已披露数据）：\n"
        f"{snapshot}\n\n"
        "请基于「业绩验证（超预期/现金流/合同负债）+ 拥挤度 + 事件」给出今天做决策的依据，"
        "输出严格 JSON（不要 markdown 代码块，不要多余文字）：\n"
        '{"target": "选股目标：方向/板块/具体个股", '
        '"logic": "选股逻辑：为什么（业绩/现金流/拥挤度/事件）", '
        '"risk": "风险提示：拥挤度/退潮/政策/回撤", '
        '"strategy_advice": "策略调整建议：今天该强化/弱化哪些选股因子（如强化业绩验证/毛利率环比，弱化换手/小市值溢价），一句话"}'
    )


def _parse_json(text: str) -> dict[str, str]:
    """从模型文本里抠 JSON（容忍前后杂字）。"""
    if not text:
        return {"target": "", "logic": "", "risk": ""}
    s = text.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        s = s.rsplit("```", 1)[0]
    try:
        d = json.loads(s)
        return {k: str(d.get(k, "")) for k in ("target", "logic", "risk", "strategy_advice")}
    except Exception:  # noqa: BLE001
        # 退化为整体存 logic（不丢内容）
        return {"target": "", "logic": text[:2000], "risk": ""}


def run_daily_judgment(judge_date: str = "") -> dict:
    """盘后判断：组装 → 调双模型 → 落库。返回 {judge_date, claude, gpt}。"""
    judge_date = judge_date or date.today().isoformat()
    db = SessionLocal()
    snapshot = ""
    try:
        snapshot = _today_snapshot(db)
    except Exception as exc:  # noqa: BLE001
        logger.warning("当天快照组装失败：%s", exc)
    finally:
        db.close()

    if not snapshot:
        return {"judge_date": judge_date, "error": "empty snapshot"}

    prompt = build_prompt(snapshot)
    both = ask_both(prompt)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    db = SessionLocal()
    try:
        for model, text in (("claude", both["claude"]), ("gpt", both["gpt"])):
            parsed = _parse_json(text)
            db.add(ModelJudgment(
                judge_date=judge_date, model=model,
                target=parsed["target"][:2000], logic=parsed["logic"][:2000],
                risk=parsed["risk"][:1000], strategy_advice=parsed.get("strategy_advice", "")[:1000],
                created_at=now,
            ))
        db.commit()
    finally:
        db.close()

    return {
        "judge_date": judge_date,
        "claude": (both["claude"] or "")[:200],
        "gpt": (both["gpt"] or "")[:200],
    }
