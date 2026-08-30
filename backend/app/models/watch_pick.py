"""明日关注记录模型：每日复盘生成的次日观察候选 + 回填验证。

设计（多源组合，随每日复盘更新）：
- 趋势组（breakout/pullback/trend_follow）：趋势延续候选，适配短线/波段
- 反转组（bottom_reversal/oversold_bounce）：超跌反转候选，适配中线/短线
- 动能组（当日涨停/放量强势）：次日承接观察候选
- 打分排序 → 每日复盘"明日关注"展示 → 回填 1/3/5 日涨跌 → 参与策略自我进化
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class WatchPick(Base):
    __tablename__ = "watch_pick"
    __table_args__ = (
        UniqueConstraint("watch_date", "ts_code", "source", name="uq_watch_date_code_source"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    watch_date = Column(String(10), nullable=False, index=True)  # 复盘日期（明日关注生成日）
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), nullable=False)
    name = Column(String(30), default="")
    source = Column(String(20), default="")  # trend_breakout / trend_pullback / trend_follow / reversal_bottom / reversal_oversold / momentum_limit / momentum_strong
    score = Column(Float)  # 关注分（refine_score + 加成）
    refine_score = Column(Float)
    close = Column(Float)  # 生成日收盘（回填基准）
    pct_chg = Column(Float)  # 生成日涨跌幅
    reasons = Column(String(500), default="")  # JSON 数组
    board = Column(String(30), default="")  # 板块
    horizon = Column(String(16), default="")  # 适配周期 key
    pct_1d = Column(Float)  # 次日涨跌（回填）
    pct_3d = Column(Float)
    pct_5d = Column(Float)
