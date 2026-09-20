"""早盘宝选股记录模型：记录每日选股 + 评分因子明细，用于按"能力"维度统计胜率。

设计目标：支持"保留高胜率能力、清理低胜率能力"的持续优化。
- 记录每日入选股票的因子明细（量比/高开/主力/5日主力/启动/吸筹/市值等）
- 回填 1/3/5 日实际涨跌幅
- 按因子维度分组统计胜率，识别哪些能力有效、哪些该清理
"""
import datetime as dt

from sqlalchemy import Column, DateTime, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class MorningPick(Base):
    """早盘宝每日选股记录。"""

    __tablename__ = "morning_pick"
    __table_args__ = (
        UniqueConstraint("pick_date", "ts_code", name="uq_morning_pick_date_code"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    pick_date = Column(String(10), nullable=False, index=True)  # 选股日
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), nullable=False)
    name = Column(String(30), default="")
    close = Column(Float)  # 竞价参考价（选股时快照价）
    score = Column(Float)  # 竞价初选分
    refine_score = Column(Float)  # 深度精选分
    suggestion = Column(String(8), default="观察")  # 重点布局/关注/观察
    direction = Column(String(8), default="hold")

    # 因子明细（JSON）：量比/高开/主力/5日主力/启动/吸筹/市值等
    factors = Column(Text, default="{}")

    # 当日表现（收盘后 15:00 统计）：当日收盘 vs 竞价参考价
    day_close = Column(Float)  # 当日收盘价
    day_pct = Column(Float)  # 当日涨幅%（当日收盘 vs 竞价价）

    # 回填结果（选股日后第 N 个交易日收盘 vs 当日收盘价）
    pct_1d = Column(Float)
    pct_3d = Column(Float)
    pct_5d = Column(Float)
    max_5d = Column(Float)  # 5 日内最高涨幅

    # 三件套止损字段（2026-09-11 接入）：入场参考价 / 止损价 / 单笔风险%（|SL|）
    entry_price = Column(Float)  # 选股时快照价（= close）
    stop_price = Column(Float)   # entry × (1 + SL)，SL 按分线（morning=short）
    risk_pct = Column(Float)     # |SL| × 100

    # 落库时刻（2026-09-11 补 · 派单 20260911-0958 §七.5）：
    # 当天「预跑批 / 锁定批」成对存在时，原先只能靠 id 顺序猜哪批先写（9-11 早盘宝 6 行事故）。
    # 有该列后可直接排序取证。历史行为 NULL（SQLite ADD COLUMN 不回填），不追。
    created_at = Column(DateTime, default=dt.datetime.now)
