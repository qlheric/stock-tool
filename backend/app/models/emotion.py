"""市场情绪周期数据模型：每日情绪指标快照。"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class EmotionDaily(Base):
    """每日市场情绪指标（涨停池/连板/晋级率/赚钱效应）。"""

    __tablename__ = "emotion_daily"
    __table_args__ = (
        UniqueConstraint("trade_date", name="uq_emotion_daily_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(10), nullable=False, index=True)

    # 涨停池统计
    limit_up_count = Column(Integer)  # 涨停家数（含ST）
    limit_down_count = Column(Integer)  # 跌停家数
    true_limit_up = Column(Integer)  # 真实涨停（排除ST）
    max_height = Column(Integer)  # 最高连板数（市场高度）

    # 赚钱效应（昨日涨停今日表现）
    prev_limit_up_count = Column(Integer)  # 昨日涨停家数
    prev_limit_up_avg_pct = Column(Float)  # 昨日涨停股今日平均涨幅%
    prev_limit_up_win_rate = Column(Float)  # 昨日涨停股今日上涨比例%

    # 亏钱效应（昨日跌停今日表现，任务18 P0-1 新增列，迁移脚本先行）
    prev_limit_down_avg_pct = Column(Float)  # 昨日跌停股今日平均涨幅%

    # 晋级率（今日涨停中昨日也涨停的比例）
    promotion_rate = Column(Float)  # 晋级率%

    # 炸板率（涨停打开比例，用涨停数环比近似）
    break_rate = Column(Float)  # 炸板率%

    # 情绪周期结论
    emotion_score = Column(Float)  # 情绪综合分 0-100
    emotion_phase = Column(String(10))  # 冰点/回暖/高潮/退潮/震荡
    label = Column(String(20))  # 描述

    # 活跃度（乐咕）
    activity = Column(Float)  # 市场活跃度%
    up_count = Column(Integer)  # 上涨家数
    down_count = Column(Integer)  # 下跌家数
