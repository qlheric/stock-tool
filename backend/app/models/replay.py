# -*- coding: utf-8 -*-
"""历史回放样本模型（任务12①，2026-09-01）：与实盘 strategy_evolution 严格分账。

回放样本用于参数进化 / 能力验证；权重下发仍只认实盘样本（strategy_evolution）。
独立表即分账——下游 refine_skills / master_strategy 只读实盘表，天然不受回放污染。
字段结构对齐 StrategyEvolution，便于复用回填（backfill）与评估口径。
"""
from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class StrategyEvolutionReplay(Base):
    """历史回放选股样本（选股日 = 回放的历史交易日）。"""

    __tablename__ = "strategy_evolution_replay"
    __table_args__ = (
        UniqueConstraint("trade_date", "strategy_type", "symbol", name="uq_replay_date_strategy_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(10), nullable=False, index=True)  # 回放的历史选股日（T）
    strategy_type = Column(String(40), nullable=False, index=True)  # screener_breakout / ...
    symbol = Column(String(10), nullable=False)
    ts_code = Column(String(16), default="")
    name = Column(String(30), default="")
    score = Column(Float)  # 命中条件数（回放初选）
    # 环境快照（历史日 T；environment 牛熊无历史落库，默认"全部"）
    environment = Column(String(10), default="全部")
    emotion_phase = Column(String(10), default="")  # 历史 EmotionDaily 快照
    gate = Column(String(10), default="")
    direction = Column(String(8), default="")
    confidence = Column(String(4), default="")
    trend_level = Column(Integer, default=0)
    signal_score = Column(Float)
    factors = Column(Text, default="{}")
    # 回填表现（T 日后第 1/3/5 个交易日收盘 vs T 日收盘）
    pct_1d = Column(Float)
    pct_3d = Column(Float)
    pct_5d = Column(Float)
    max_5d = Column(Float)
    win_3d = Column(Integer, default=0)
    hit_3d = Column(Integer, default=0)
    # R-multiple 字段（回放无入场/止损价，暂置空；R 口径 E(R) 留待后续补 price_levels 回放）
    entry_price = Column(Float)
    stop_price = Column(Float)
    risk_pct = Column(Float)
    r_1d = Column(Float)
    created_at = Column(String(19), default="")
    # 分账字段（派单 20260910-2315）：replay_batch 可整体回滚/对比；factor_snapshot 存当日因子快照 JSON
    replay_batch = Column(String(20), default="")
    factor_snapshot = Column(Text, default="{}")
