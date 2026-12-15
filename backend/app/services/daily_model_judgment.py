# -*- coding: utf-8 -*-
"""每天盘后模型判断（第五步：嫁接高等模型每天实时改进化策略）。

流程：组装当天数据快照（选股/预告方向/新闻发酵/情绪）→ 喂 claude + gpt 双模型
→ 模型给出「选股目标 + 选股逻辑 + 风险提示」→ 落库 model_judgment（供前端展示 + 审计）。

铁律：模型判断是参考信号，不是交易指令；point-in-time 只用当天已披露数据。
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime

from sqlalchemy import text

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.model_judgment import ModelJudgment
from app.services.llm_service import ask_both

logger = get_logger("daily_model_judgment", "calc")


def _latest_trade_date(db, upto: str = "") -> str:
    """最新已有日K的交易日（盘后跑时就是当天；凌晨补跑时不会错拿次日）。
    2026-12-16 全量审查：`upto` 给了就取 <= upto 的最大交易日（补跑历史日期时不拿未来）。"""
    if upto:
        d = db.execute(text("SELECT MAX(trade_date) FROM kline_daily WHERE trade_date<=:u"),
                       {"u": upto}).scalar()
    else:
        d = db.execute(text("SELECT MAX(trade_date) FROM kline_daily")).scalar()
    return str(d)[:10] if d else (upto or date.today().isoformat())


def _pick_rows(db, table: str, d: str, limit: int = 5) -> list[tuple]:
    """当天选股名单（名称/代码/评分/方向）。当日无记录则空。"""
    try:
        return db.execute(text(
            f"SELECT name, ts_code, ROUND(IFNULL(score,0),1), IFNULL(direction,'') "
            f"FROM {table} WHERE pick_date=:d ORDER BY IFNULL(score,0) DESC LIMIT :n"
        ), {"d": d, "n": limit}).fetchall()
    except Exception as exc:  # noqa: BLE001
        logger.warning("快照取 %s 名单失败：%s", table, exc)
        return []


def _turnover_map(db, d: str, codes: list[str]) -> dict[str, float]:
    """给定代码 → 各自最新换手率（daily_basic_hist）。取不到就空（不编）。"""
    out: dict[str, float] = {}
    for c in codes:
        try:
            r = db.execute(text(
                "SELECT turnover_rate FROM daily_basic_hist WHERE ts_code=:c AND trade_date<=:d "
                "ORDER BY trade_date DESC LIMIT 1"), {"c": c, "d": d}).scalar()
        except Exception as exc:  # noqa: BLE001
            logger.warning("快照取换手率失败（%s）：%s", c, exc)
            continue
        if r is not None:
            out[c] = float(r)
    return out


def _today_snapshot(db, judge_date: str = "") -> str:
    """组装当天数据快照（文本，喂模型）。只用当天已披露数据（point-in-time）。

    2026-11-18 补（老大拍板）：原先只给「早盘宝 N 只、盘尾宝 N 只」的数量、没有名单，
    也没有涨跌停家数与换手率 ⇒ claude 直接拒答（「基于残缺信息做选股决策会是编造」，见 §六.10）。
    现补齐四项：①选股名单 ②涨跌停/涨跌家数 ③换手率 ④业绩预告明细。
    """
    parts = []
    # 2026-12-16 全量审查 PIT 修：所有查询加 <= judge_date 上界（原实现补跑历史日期会拿未来数据）
    d = _latest_trade_date(db, judge_date)

    # 1. 业绩预告方向 + 明细（近 3 天）
    fc = db.execute(text(
        "SELECT type, COUNT(*) FROM financial_forecast "
        "WHERE ann_date >= date(:d,'-3 day') AND ann_date <= :d GROUP BY type ORDER BY COUNT(*) DESC"
    ), {"d": d}).fetchall()
    if fc:
        parts.append("【业绩预告方向】" + "，".join(f"{t}{c}家" for t, c in fc))
    fcd = db.execute(text(
        "SELECT ts_code, type, p_change_min, p_change_max, ann_date FROM financial_forecast "
        "WHERE ann_date >= date(:d,'-3 day') AND ann_date <= :d "
        "ORDER BY ann_date DESC, ABS(IFNULL(p_change_max,0)) DESC LIMIT 8"
    ), {"d": d}).fetchall()
    if fcd:
        parts.append("【业绩预告明细】" + "；".join(
            f"{c} {t}" + (f" 同比[{a:.0f}%,{b:.0f}%]" if a is not None and b is not None else "")
            + f"({ad})" for c, t, a, b, ad in fcd))

    # 2. 当天选股名单（不是只报数量）
    m_rows = _pick_rows(db, "morning_pick", d)
    t_rows = _pick_rows(db, "tail_pick", d)
    if m_rows:
        parts.append("【早盘宝名单】" + "；".join(f"{n}({c}) 评分{s} {dr}" for n, c, s, dr in m_rows))
    else:
        parts.append("【早盘宝名单】今日 0 只（情绪闸门拦截或无入选）")
    if t_rows:
        parts.append("【盘尾宝名单】" + "；".join(f"{n}({c}) 评分{s} {dr}" for n, c, s, dr in t_rows))
    else:
        parts.append("【盘尾宝名单】今日 0 只")

    # 3. 情绪 + 涨跌停/涨跌家数（拥挤度与赚钱效应的原料）
    emo = db.execute(text(
        "SELECT trade_date, emotion_score, emotion_phase, limit_up_count, limit_down_count, "
        "up_count, down_count, max_height FROM emotion_daily WHERE trade_date<=:d "
        "ORDER BY trade_date DESC LIMIT 1"), {"d": d}).fetchone()
    if emo:
        parts.append(
            f"【情绪温度】{emo[1]} 分 · {emo[2]}（{emo[0]}）｜涨停 {emo[3]} / 跌停 {emo[4]}，"
            f"上涨 {emo[5]} / 下跌 {emo[6]}，最高连板 {emo[7]}")

    # 4. 换手率（拥挤度）——选中股逐个给，取不到就不写
    codes = [r[1] for r in (m_rows + t_rows)]
    tmap = _turnover_map(db, d, codes)
    if tmap:
        parts.append("【换手率】" + "，".join(f"{c} {v:.2f}%" for c, v in tmap.items()))

    # 5. 新闻发酵（近 1 天快讯 top）
    news = db.execute(text(
        "SELECT title FROM news_flash WHERE publish_time >= datetime(:d,'-1 day') "
        "AND publish_time < date(:d,'+1 day') "
        "ORDER BY publish_time DESC LIMIT 8"), {"d": d}).fetchall()
    if news:
        parts.append("【新闻发酵】" + "；".join(n[0] for n in news))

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


_FIELDS = ("target", "logic", "risk", "strategy_advice")


def _extract_json_object(text: str) -> str:
    """从混杂文本里抠出第一个配对完整的 `{...}`（跳过字符串内的花括号）。

    2026-11-04 老大拍板新增：模型答了但前后有解释、或 JSON 被 markdown 包裹时，
    原实现整段 `json.loads` 失败 ⇒ 退化成「target 留空、全文进 logic」，
    导致当日 claude 判断缺 target（11-03 / 11-04 各中一次）。
    """
    start = text.find("{")
    if start < 0:
        return ""
    depth = 0
    in_str = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return ""


def _salvage_fields(text: str) -> dict[str, str]:
    r"""字段级抢救：JSON 被平台/代理**截断**时，逐字段正则抠取（2026-11-27 实证新增）。

    事故：11-27 / 11-27 补跑，claude 两次都在 `{"target": "...", "l` 处被截断（约 460 字），
    大括号永不闭合 ⇒ `_extract_json_object` 返回空 ⇒ 退化成 target 空、全文进 logic。
    max_tokens=2000 远未到，属**上游截断**（代理/中转层），改 token 没用。
    对策：只要某个字段的引号完整，就单独抠出来——不要求整段 JSON 合法。
    """
    out: dict[str, str] = {}
    for key in _FIELDS:
        m = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % re.escape(key), text)
        if not m:
            continue
        raw = m.group(1)
        try:
            out[key] = json.loads('"' + raw + '"')
        except Exception:  # noqa: BLE001
            out[key] = raw
    return out


def _parse_json(text: str) -> dict[str, str]:
    """从模型文本里抠 JSON（容忍代码块 / 前后杂字 / 多余解释）。"""
    if not text:
        return {k: "" for k in _FIELDS}
    s = text.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else s
        s = s.rsplit("```", 1)[0]
    # ①整段；②大括号配对抠出的对象（2026-11-04 加固）
    for cand in (s, _extract_json_object(s)):
        if not cand:
            continue
        try:
            d = json.loads(cand)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(d, dict):
            got = {k: str(d.get(k, "")) for k in _FIELDS}
            if any(v.strip() for v in got.values()):
                return got
    # ③字段级抢救（2026-11-27 加）：整段 JSON 被截断、但个别字段完整时，救回 target 等
    salvaged = _salvage_fields(s)
    if any(v.strip() for v in salvaged.values()):
        got = {k: salvaged.get(k, "") for k in _FIELDS}
        got["logic"] = got.get("logic") or text[:2000]  # logic 全无时保留原文
        return got

    # 仍失败才退化为整体存 logic（不丢内容）
    return {"target": "", "logic": text[:2000], "risk": "", "strategy_advice": ""}


def run_daily_judgment(judge_date: str = "") -> dict:
    """盘后判断：组装 → 调双模型 → 落库。返回 {judge_date, claude, gpt}。"""
    judge_date = judge_date or date.today().isoformat()
    db = SessionLocal()
    snapshot = ""
    try:
        snapshot = _today_snapshot(db, judge_date)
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
            # 2026-12-16 交叉验证修：若该模型本次返回空/无法解析，**保留当日旧行**，不能先删再写空行。
            if not any((parsed.get(k) or "").strip() for k in _FIELDS):
                logger.warning("模型判断 %s 为空（本次未落库，保留当日旧行待重跑）", model)
                continue
            # 2026-12-16 全量审查修：原只 add 不删 ⇒ 同日同 model 重跑产生重复行（实测 12-11/12-08/12-04/11-27 都重复）。
            #   改成写前删同日同 model 的旧行，再插新行（保留最新一次）。
            db.query(ModelJudgment).filter(
                ModelJudgment.judge_date == judge_date, ModelJudgment.model == model
            ).delete(synchronize_session=False)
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
