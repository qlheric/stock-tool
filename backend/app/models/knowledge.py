"""P3 战法知识库 ORM 模型：游资心法知识（23 位游资心法提炼）。

StrategyKnowledge：内置战法知识表，按 key 唯一、category 建索引，
首次访问时由 knowledge_service.seed_knowledge_if_empty() 幂等写入 8 条。
"""
from sqlalchemy import Column, Integer, String, Text

from app.core.database import Base


class StrategyKnowledge(Base):
    """战法知识库：一条记录对应一套战法/心法，前端按流派筛选展示。"""

    __tablename__ = "strategy_knowledge"

    id = Column(Integer, primary_key=True, autoincrement=True)
    key = Column(String(32), unique=True, nullable=False)  # 战法唯一标识，如 "dragon_main"
    name = Column(String(32), nullable=False)  # 战法名，如 "龙头主升战法"
    category = Column(String(16), nullable=False, index=True)  # 流派：龙头战法/打板/低吸/趋势/纪律/情绪
    env = Column(Text, default="")  # 适用环境（什么行情/什么前提）
    trigger = Column(Text, default="")  # 触发条件（满足哪些条件才用）
    entry = Column(Text, default="")  # 买入要点
    stop = Column(Text, default="")  # 止损规则
    exit = Column(Text, default="")  # 卖出规则
    risk = Column(Text, default="")  # 风险提示
    source = Column(String(64), default="")  # 素材来源，统一 "23位游资心法(youzi-trading-skill)"
    sort_order = Column(Integer, default=0)  # 展示排序
