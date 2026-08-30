"""A杀反抽战法 · 独立进化技能模型。

独立于项目整体策略进化（strategy_evolution/evolution_skill）：
只针对"进入时机"优化 —— 按 回撤档位 × RSI × 量比 分组提炼反抽胜率，
状态：强化(样本≥10 且 3日胜率≥55%) / 稳定(≥45%) / 观察 / 淘汰(<40%)。
选股认证策略（主升认证条件）不做本质改变，进化只调优时机参数。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class ReboundSkill(Base):
    __tablename__ = "rebound_skill"
    __table_args__ = (
        UniqueConstraint("band", "rsi_bucket", "vr_bucket", name="uq_rebound_skill_bucket"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    band = Column(String(16), nullable=False)  # 回撤档位：-40~-50 / -50~-60 / <-60
    rsi_bucket = Column(String(16), default="")  # RSI 区间：<35 / 35-45 / 45-55
    vr_bucket = Column(String(16), default="")  # 量比区间：<1.5 / 1.5-2 / >2
    skill_name = Column(String(64), default="")
    description = Column(String(300), default="")
    sample_count = Column(Integer, default=0)
    win_1d = Column(Float)
    win_3d = Column(Float)
    win_5d = Column(Float)
    avg_5d = Column(Float)
    status = Column(String(10), default="观察")
    weight = Column(Float, default=1.0)
    last_updated = Column(String(19), default="")
