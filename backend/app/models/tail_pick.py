"""盘尾宝选股记录模型：记录每日综合选股结果，用于后续胜率统计验证。"""
from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class TailPick(Base):
    """盘尾宝每日选股记录。

    pick_date:  选股日（交易日）
    ts_code:    股票代码
    close:      选股日收盘价
    score:      综合评分
    direction:  综合方向（buy/hold）
    confidence: 置信度（强/中/弱）
    reasons:    入选理由（JSON 数组字符串）
    factors:    能力维度因子明细（JSON：pe_ttm/main_net_5d/pct_5d/pct_20d/turnover_rate/
                profit_effect/value_latent/pullback_latent/direction + tail_dims 命中集），
                供"尾盘宝能力维度独立进化"（tail_dim，2026-08-29 D6①）重建维度。
    pct_1d:     次日涨跌幅%（回填）
    pct_3d:     3 日涨跌幅%（回填）
    pct_5d:     5 日涨跌幅%（回填）
    max_5d:     5 日内最高涨幅%（回填，用于止盈潜力评估）
    """

    __tablename__ = "tail_pick"
    __table_args__ = (
        UniqueConstraint("pick_date", "ts_code", name="uq_tail_pick_date_code"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    pick_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), nullable=False)
    name = Column(String(30), default="")
    close = Column(Float)
    score = Column(Float)
    direction = Column(String(8), default="buy")
    confidence = Column(String(4), default="中")
    reasons = Column(String(1000), default="")
    factors = Column(Text, default="{}")
    pct_1d = Column(Float)
    pct_3d = Column(Float)
    pct_5d = Column(Float)
    max_5d = Column(Float)

    # 三件套止损字段（2026-09-11 接入）：入场参考价 / 止损价 / 单笔风险%（|SL|）
    entry_price = Column(Float)  # 选股日快照价（= close）
    stop_price = Column(Float)   # entry × (1 + SL)，SL 按分线（tail=short_mid→mid）
    risk_pct = Column(Float)     # |SL| × 100
