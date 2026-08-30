"""预警规则与触发记录 ORM 模型。"""
from sqlalchemy import Column, Float, Integer, String, Text

from app.core.database import Base


class AlertRule(Base):
    """预警规则。

    cond_type:
      - price:     价格类 {op: gt|lt, value: float}           突破/跌破某价位
      - indicator: 指标类 {ind: macd_golden|kdj_golden|rsi_oversold|rsi_overbought|volume_surge}
      - signal:    信号类 {direction: buy|sell}                信号方向变化
      - fund:      资金类 {type: big_deal_buy|big_deal_sell}   大单异动
    channels: ["inapp", "email"]
    """

    __tablename__ = "alert_rule"

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(8), nullable=False)
    name = Column(String(64), nullable=False, default="")
    cond_type = Column(String(16), nullable=False)  # price/indicator/signal/fund
    params_json = Column(Text, default="{}")
    channels_json = Column(Text, default='["inapp"]')
    cooldown_minutes = Column(Integer, default=30)  # 冷却时间（分钟）
    enabled = Column(Integer, default=1)
    created_at = Column(String(19), default="")
    last_triggered_at = Column(String(19), default="")  # 最近触发时间（冷却用）


class AlertRecord(Base):
    """预警触发记录。"""

    __tablename__ = "alert_record"

    id = Column(Integer, primary_key=True, autoincrement=True)
    rule_id = Column(Integer, nullable=False, index=True)
    ts_code = Column(String(16), nullable=False, index=True)
    content = Column(Text, default="")  # 触发内容（含当时的行情快照）
    triggered_at = Column(String(19), nullable=False)
    status = Column(String(16), default="created")  # created/sent/failed
