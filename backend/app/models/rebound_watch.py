"""A杀反抽战法 · 观察池模型：跟踪历史上满足主升认证条件的妖股/龙头（含一鸣食品这类标的）。

核心逻辑（观察池模式，不是每天选新股）：
- 凡是过去/现在满足"主升认证"（近60日连板≥8板 或 10日累计涨幅≥150% + 成交额放大≥3倍）的股票
  划入观察池持续跟踪，等待 A 字杀跌后的反抽布局时机；
- 状态机：main_up(主升结束待深跌) → deep(已深跌待急跌确认) → crash(急跌完成待止跌) → ready(可布局)
- 新满足条件的股票自动入池（added_date=当天，前端标"新入池"）。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class ReboundWatch(Base):
    """A杀反抽观察池。

    status: main_up / deep / crash / ready
    """

    __tablename__ = "rebound_watch"
    __table_args__ = (
        UniqueConstraint("ts_code", name="uq_rebound_watch_ts"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), nullable=False)
    name = Column(String(30), default="")
    # 主升认证证据
    max_limit_days = Column(Integer)  # 最大连板数
    cum10_max = Column(Float)  # 10日最大累计涨幅%
    amount_ratio = Column(Float)  # 成交额放大倍数
    peak_high = Column(Float)  # 主升最高价
    # 状态机
    status = Column(String(10), default="main_up", index=True)
    added_date = Column(String(10), nullable=False, index=True)  # 入池日
    last_check_date = Column(String(10), default="")  # 最后检查日
    # 最新状态快照（前端展示）
    drawdown_now = Column(Float)  # 当前回撤%
    rsi_now = Column(Float)  # 当前 RSI(14)
    volume_ratio_now = Column(Float)  # 当前量比
    pattern_now = Column(String(16), default="")  # 当前止跌形态
    crash_count = Column(Integer, default=0)  # 急跌次数
    drop_days = Column(Integer, default=0)  # 急跌段天数
    target_price = Column(Float)  # 反弹目标
    stop_price = Column(Float)  # 止损
    trigger_count = Column(Integer, default=0)  # 历史触发布局次数
    reasons = Column(String(500), default="")  # 认证理由（JSON 数组字符串）
