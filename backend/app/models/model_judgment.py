# -*- coding: utf-8 -*-
"""模型判断落库模型（Beta 4.0 新工程第五步：嫁接高等模型每天实时判断）。

每天盘后调 claude + gpt 双模型，对「当天选股/预告方向/新闻发酵/情绪」给出
选股目标 + 选股逻辑 + 风险提示，落库供前端展示 + 审计。

铁律：模型判断是**参考信号**，不是交易指令；落库可审计、可回滚。
"""
from sqlalchemy import Column, Integer, String

from app.core.database import Base


class ModelJudgment(Base):
    """模型每天判断结果（judge_date + model 唯一，可重跑覆盖）。"""

    __tablename__ = "model_judgment"

    id = Column(Integer, primary_key=True, autoincrement=True)
    judge_date = Column(String(10), nullable=False, index=True)  # 判断日期 YYYY-MM-DD
    model = Column(String(20), default="")                       # claude / gpt
    target = Column(String(2000), default="")                    # 选股目标（方向/板块/个股）
    logic = Column(String(2000), default="")                     # 选股逻辑（为什么）
    risk = Column(String(1000), default="")                      # 风险提示
    strategy_advice = Column(String(1000), default="")           # 策略调整建议（强化/弱化哪些因子）
    created_at = Column(String(20), default="")                  # 生成时间 YYYY-MM-DD HH:MM:SS
