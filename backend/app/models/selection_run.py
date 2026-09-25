# -*- coding: utf-8 -*-
"""选股层「完成记录」—— 区分「跑了、0 合格」与「没跑」的**唯一凭据**（2026-09-25 立）。

来历（DSH 派单 `00-Inbox/Dispatch-Queue/20260925-1921-dsh-claude-selection-run-completion-record.md`）：
生产端原先**没有任何字段**能区分
  「选股层跑了、今日 0 只合格」 与 「选股层没跑／中断」——
两者在库里**都表现为选股侧 0 条** ⇒ 终极页三态里的 `empty` 态**永远不可达**（死代码化）。

设计（派单 §三.1 二选一，本表取「新增一张 run 记录表」，理由）：
  - **为什么不给 `evolution_round` 加列**：`evolution_round` 行由 `run_evolution_round()`
    在**选股层跑完之后**才创建（`app/collectors/jobs.py:487` 兜底链顺序 = record → 回填/提炼 → round）
    ⇒ 选股层跑完的那一刻该行还不存在，「0 合格」这个事实**无处可写**。
  - 本表由 `app/services/evolution_service.py::_record_selection_completion()` **唯一生产**，
    且与 `strategy_evolution` 行**同一次 `commit()`** 落库 ⇒ 两条事实不会分叉。
  - 建表：新增表走 `Base.metadata.create_all`（应用启动 `app/main.py:38` 自动建），
    与 `shadow_pick` / `regime_gate_shadow` 同款 —— `ensure_schema_columns` **只补列、不建表**。

⚠️ 本表**不是**「有没有选到票」的判据（那是 `strategy_evolution` 的行数）；
它回答的是「**选股层这一轮跑完了没有**」。消费侧唯一入口 = `_selection_state()`。
"""
from sqlalchemy import Column, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class SelectionRun(Base):
    """选股层每交易日一条完成记录（`trade_date` 唯一 ⇒ 幂等 upsert）。"""

    __tablename__ = "selection_run"
    __table_args__ = (UniqueConstraint("trade_date", name="uq_selection_run_date"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(10), nullable=False)  # 归属交易日（= 选股行戳的 trade_date）
    ran_at = Column(String(19), default="")  # 真正跑完的时刻（YYYY-MM-DD HH:MM:SS）
    qualified_count = Column(Integer, default=0)  # 选股侧合格条数（**0 是合法值**，不是「没跑」）
    as_of = Column(String(10), default="")  # 数据日期（写记录时 kline_daily 的最大交易日）
    strategies_attempted = Column(Integer, default=0)  # 13 条核心策略中**成功返回**的条数
    note = Column(Text, default="")  # 人话备注（本轮为何被判「跑完」）
