"""生产选股记录 → `list[Signal]`（阶 1）。设计依据：r380 设计件 §3.2。

两条纪律（都来自已付代价的教训）：

1. **不在这里排序**。生产侧现有排序口径是 `(有无止损价, -score)`
   （`app/services/ultimate_strategy_service.py:123`）——那是**「人力可操作」口径**，
   不是引擎的 conviction。适配层只产出 `Signal`，**排序交给 `construction.target_weights()`**；
   混用 = 同一件事两处口径（`v1.8.71①`：改一处 = 没改）。
2. **`score → value` 的映射只此一处实现**（`score_to_value`），且被单测锁死。

口径说明（**待 DSH 复核**）：设计件 §3.2 要求「归一化窗口在设计评审时定死」。本轮改用
**期内百分位**（`rank / n`，值域 `(0, 1]`）：scale-free —— 不需要一个会随行情漂移的
「窗口常量」，因此把「窗口该定多少」这个问题直接消掉。若 DSH 要固定窗口口径，改 `score_to_value`
一处即可（下游不再重复实现）。
"""

from __future__ import annotations

from typing import Sequence

from app.quant.signal import Signal, from_confidence


def score_to_value(scores: Sequence[float]) -> list[float]:
    """`score` → `value ∈ (0, 1]` 的**唯一**映射：期内百分位（并列取平均秩）。

    - 空输入 ⇒ 空列表；
    - 并列取平均秩（全部相等 ⇒ 各票得**同一个值**，不做假区分；注意此时不是 1.0）；
    - 值域恒为 `(0, 1]`（最小 `1/n`、最大 `1.0`）；
    - 输入里**不允许** `None`（调用方须先把无 score 的记录降级为 `abstained`）。
    """
    n = len(scores)
    if n == 0:
        return []
    if any(s is None for s in scores):
        raise ValueError("score_to_value 收到 None：无 score 的记录请先降级为 abstained 信号")

    order = sorted(range(n), key=lambda i: scores[i])
    ranks = [0.0] * n
    i = 0
    while i < n:  # 并列 → 平均秩
        j = i
        while j + 1 < n and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0  # 1-based 平均秩
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return [r / n for r in ranks]


def signals_from_evolution(
    rows,
    date: str,
    strategy_weights: dict[str, float] | None = None,
) -> list[Signal]:
    """`StrategyEvolution` 行 → `list[Signal]`。

    - 同一 `ts_code` 多策略命中 ⇒ 取 `score` 最大的一条（与生产去重口径一致）。
    - `score is None` ⇒ **abstained 信号**（`metadata.abstained=True`，`value=0`）：
      组合阶段从分子分母同时剔除，而不是当「中性票」放行（`app/quant/signal.py` 的核心语义）。
    - `date` 用**选股日**（`StrategyEvolution.trade_date`），不是成交日 —— 引擎按
      「信号 T 日确认、T+1 开盘成交」推进（`v1.8.72①` 同族的时点纪律）。
    """
    deduped: dict[str, object] = {}
    for r in rows:
        code = getattr(r, "ts_code", "") or getattr(r, "symbol", "")
        if not code:
            continue
        cur = deduped.get(code)
        if cur is None or (getattr(r, "score", None) or 0.0) > (getattr(cur, "score", None) or 0.0):
            deduped[code] = r

    if rows and not deduped:
        # 🔴 2026-09-23 R383 实测补：把**元组行**（`sqlite3.row` / `select(列…)`）喂进来时，
        # 行对象没有 `ts_code`/`symbol` 属性 ⇒ 全部被跳过 ⇒ **静默返回空信号表**，
        # 引擎照跑、判据全绿、只是「什么都没买」——正是本项目最贵的那类失败形态
        # （`v1.8.79`：返回空/默认值最阴）。故此处**必须 RAISE**，不许安静地空手而归。
        raise ValueError(
            f"signals_from_evolution：{len(rows)} 行输入但解析出 0 条信号 —— "
            "行对象须带 ts_code/symbol 属性（`select(StrategyEvolution)` 的 ORM 行）；"
            "元组行请改用列名映射后再传"
        )

    codes = list(deduped.keys())
    scored = [c for c in codes if getattr(deduped[c], "score", None) is not None]
    values = score_to_value([float(getattr(deduped[c], "score")) for c in scored])
    value_by_code = dict(zip(scored, values))

    out: list[Signal] = []
    for code in codes:
        row = deduped[code]
        model_name = getattr(row, "strategy_type", "") or "evolution"
        if code not in value_by_code:
            s = Signal(
                model_name=model_name, ts_code=code, date=date, value=0.0,
                reasoning="score 缺失 ⇒ abstained（不伪造中性票放行）",
                metadata={"abstained": True},
            )
        else:
            # A 股无个股做空，方向恒 LONG；置信度 = 期内百分位
            s = from_confidence(
                model_name, code, date, direction=1,
                confidence=value_by_code[code],
                reasoning="StrategyEvolution score 期内百分位",
                components={"score": float(getattr(row, "score"))},
            )
        out.append(s)
    return out
