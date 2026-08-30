"""P0 风控 ORM 模型：资金账本 / 权益快照 / 交易计划。

- CapitalLedger：年初资金与出入金流水（年度收益仪表盘的资金基准）
- EquitySnapshot：每日收盘权益快照（回撤预警的数据基础）
- TradePlan：交易计划执行跟踪（买入逻辑/止损/止盈/仓位 → 复盘对照）
"""
from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class CapitalLedger(Base):
    """资金账本：年初资金基准 + 年内出入金。"""

    __tablename__ = "capital_ledger"

    id = Column(Integer, primary_key=True, autoincrement=True)
    entry_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    entry_type = Column(String(16), nullable=False)  # init/deposit/withdraw
    amount = Column(Float, nullable=False)  # 金额（元，正数；withdraw 记账时按负数计入）
    note = Column(String(100), default="")


class EquitySnapshot(Base):
    """每日收盘权益快照（按 trade_date 唯一，重复写入覆盖）。"""

    __tablename__ = "equity_snapshot"
    __table_args__ = (
        UniqueConstraint("trade_date", name="uq_equity_snapshot_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(10), nullable=False, index=True)
    equity = Column(Float, nullable=False)  # 当日总权益 = 资金基准 + 已实现 + 浮动
    base_capital = Column(Float, default=0.0)  # 当日资金基准（年初资金+出入金）
    realized_pnl = Column(Float, default=0.0)  # 当年已实现盈亏
    float_pnl = Column(Float, default=0.0)  # 浮动盈亏
    daily_pnl_pct = Column(Float, default=0.0)  # 相对上一快照的日涨跌 %
    peak_equity = Column(Float, default=0.0)  # 历史峰值权益
    drawdown_pct = Column(Float, default=0.0)  # 相对峰值回撤 %（负数）
    intraday_frozen = Column(Integer, default=0)  # 日内熔断标志（当日 -2% 停止开新仓）


class TradePlan(Base):
    """交易计划：开仓前写清逻辑/止损/止盈/仓位，事后复盘对照。"""

    __tablename__ = "trade_plan"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(8), nullable=False)
    name = Column(String(32), default="")
    plan_date = Column(String(10), nullable=False, index=True)  # 计划日期
    buy_logic = Column(Text, default="")  # 买入逻辑（为什么买）
    entry_price = Column(Float)  # 计划买入价（或区间中枢）
    stop_price = Column(Float)  # 止损价
    target_price = Column(Float)  # 目标价（止盈）
    position_pct = Column(Float)  # 计划仓位 %（占总资金）
    status = Column(String(12), default="planned")  # planned/executed/closed/abandoned
    exec_date = Column(String(10), default="")  # 实际买入日期
    exec_price = Column(Float)  # 实际买入价
    exit_date = Column(String(10), default="")  # 卖出日期
    exit_price = Column(Float)  # 卖出价
    exit_reason = Column(String(50), default="")  # 卖出原因（止盈/止损/破位/主动）
    result_pnl_pct = Column(Float)  # 结果盈亏 %
    review = Column(Text, default="")  # 复盘结论
    created_at = Column(String(19), default="")
