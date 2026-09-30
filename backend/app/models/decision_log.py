# -*- coding: utf-8 -*-
"""决策日志表 `decision_log` —— 「这一笔决策当初对不对」的**唯一台账**（2026-09-28 立）。

来历（DSH 派单 `00-Inbox/Dispatch-Queue/20260928-1450-dsh-claude-decision-log-reflection-mvp.md`
＋ 字段级 spec `01-Projects/Active/stock-tool/knowledge/decisions/2026-09-28-decision-log-reflection-loop-spec-dsh.md`
（老大 2026-09-28 已拍、定稿）；机制出处 = TradingAgents 的 reflection 一段，**只抄机制、不装项目**）。

现状缺口：已有 `strategy_evolution`（环境×策略胜率）／`backtest_framework`（切分回测）／
21:00 复盘，但都只统计到「**策略层 / 环境层**」—— 没有「**这一笔决策**当初对不对」。
本表补的就是这层地基：一次决策一行，事后由回填 job 取**真实结果**写回。

## 两条硬约束（实现与判据都挂在这上面）
1. **只追加**：决策时字段（`DECISION_FIELDS`，见 service）**事后不得回改** —— 回改即伪造决策语境。
   回填 job 只许写 `BACKFILL_FIELDS`（`status`/`realized_ret_raw`/`bench_code`/`bench_ret`/`alpha`/
   `exit_at`/`fill_price`/`backfilled_at`/`data_src`/`void_reason`），且**仅对 `status='pending'` 的行**。
2. **`reflection` 不落列**：反思段是「已实现收益」的**纯函数**（`decision_log_service.reflection_of`），
   按需生成 ⇒ 天然满足 spec「**只注入、绝不回写日志**」与「生成只读日志」。

建表：新增表走 `Base.metadata.create_all`（应用启动 `app/main.py:38` 自动建），
与 `shadow_pick`/`regime_gate_shadow`/`selection_run` 同款 —— `ensure_schema_columns` 只补列、不建表。
⚠️ 本表与进化权重面**无关**（派单 §三硬边界，与 `2315` 同边界）：没有任何下游读它来下发权重。
"""
from sqlalchemy import Column, Float, Integer, String, Text

from app.core.database import Base


class DecisionLog(Base):
    """单次决策一行（追加式）。"""

    __tablename__ = "decision_log"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # ---------- 决策时字段（append-only，事后禁改） ----------
    decided_at = Column(String(32), nullable=False, index=True)  # 实测 ISO 含时区，禁占位符
    code = Column(String(16), nullable=False, index=True)  # ts_code（如 603019.SH）—— K 线 join 键
    name = Column(String(32), default="")
    direction = Column(String(8), nullable=False)  # BUY / HOLD / SELL / AVOID
    rating = Column(String(8), default="")  # 评级（二期分组评分用）
    strategy_id = Column(String(64), default="")
    strategy_version = Column(String(32), default="")
    signals = Column(Text, default="{}")  # JSON：因子名／阈值／命中值
    entry_plan = Column(Text, default="{}")  # JSON：分批价／仓位%／止损
    horizon_days = Column(Integer, nullable=False)  # 预期持有期（交易日数）—— 决定何时回填
    source = Column(String(16), default="")  # 决策来源：human / agent / strategy
    run_id = Column(String(40), default="")  # 网格续跑标识（二期用）
    reason = Column(Text, default="")  # 决策理由：原始自然语言，**逐字保留、事后不回改**
    confidence = Column(Integer)  # 置信度 0–100（来源同 reason）
    refs = Column(Text, default="[]")  # JSON 数组：决策时引用的件路径／数据快照标识

    # ---------- 回填列（job 唯一可写面） ----------
    status = Column(String(10), default="pending", index=True)  # pending / realized / void
    realized_ret_raw = Column(Float)  # 个股区间收益（按可成交价）
    bench_code = Column(String(16), default="")  # 基准代码（默认中证全指）
    bench_ret = Column(Float)  # 基准同期收益
    alpha = Column(Float)  # = realized_ret_raw − bench_ret
    exit_at = Column(String(10))  # 出场交易日（YYYY-MM-DD）
    fill_price = Column(Float)  # 入场成交价（可成交口径）
    backfilled_at = Column(String(32))  # 回填刻（ISO 含时区）
    data_src = Column(String(64), default="")  # 数据来源留痕（本地表／在线源；缺基准时显式标注）
    void_reason = Column(String(32), default="")  # status='void' 的原因（如 all_limit_up）
