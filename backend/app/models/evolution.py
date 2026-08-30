"""策略自我进化 ORM 模型（每日选股快照 + 回填表现 + 提炼技能）。

闭环：
1. 每日复盘后记录当日各策略选股（含环境/信号/阈值快照）→ strategy_evolution
2. 后续交易日回填实际表现（1/3/5 日涨跌、达标率）→ 同一表
3. 按"环境 × 策略"分组统计胜率/达标率 → 提炼技能 → evolution_skill
4. 强化/稳定/淘汰 状态驱动选股加成（自我进化）
"""
from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class StrategyEvolution(Base):
    """单条选股记录（每日各策略，含环境与阈值快照，回填表现）。"""

    __tablename__ = "strategy_evolution"
    __table_args__ = (
        UniqueConstraint("trade_date", "strategy_type", "symbol", name="uq_evol_date_strategy_symbol"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_date = Column(String(10), nullable=False, index=True)  # 选股日
    strategy_type = Column(String(40), nullable=False, index=True)  # morning/tail/screener_breakout/.../industry/build_candidate
    symbol = Column(String(10), nullable=False)
    ts_code = Column(String(16), default="")
    name = Column(String(30), default="")
    score = Column(Float)  # 策略评分（入选时）
    # 环境快照（选股日市场状态）
    environment = Column(String(10), default="")  # 牛/熊/震荡
    emotion_phase = Column(String(10), default="")  # 情绪周期
    gate = Column(String(10), default="")  # 赚钱效应闸门
    # 信号快照（可提炼因子）
    direction = Column(String(8), default="")
    confidence = Column(String(4), default="")
    trend_level = Column(Integer, default=0)
    signal_score = Column(Float)
    factors = Column(Text, default="{}")  # 额外因子 JSON
    # 回填表现（选股日后第 N 个交易日收盘 vs 选股日收盘）
    pct_1d = Column(Float)
    pct_3d = Column(Float)
    pct_5d = Column(Float)
    max_5d = Column(Float)  # 5 日内最高涨幅
    win_3d = Column(Integer, default=0)  # 3 日为正
    hit_3d = Column(Integer, default=0)  # 3 日 ≥3% 达标
    # R-multiple 期望值评估（D8⑤，2026-08-30）：风险 = |入场-止损|/入场
    entry_price = Column(Float)  # 入场参考价（选股时）
    stop_price = Column(Float)   # 止损价（选股时）
    risk_pct = Column(Float)     # 单笔风险%（(入场-止损)/入场×100）
    r_1d = Column(Float)         # 1 日收益的 R 倍数（pct_1d/risk_pct，回填时算）
    created_at = Column(String(19), default="")


class EvolutionSkill(Base):
    """进化技能（环境×策略组合的胜率/达标率提炼结果）。"""

    __tablename__ = "evolution_skill"
    __table_args__ = (
        UniqueConstraint("environment", "strategy_type", "skill_key", name="uq_skill_env_strategy_key"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    environment = Column(String(10), nullable=False, default="全部")  # 牛/熊/震荡/全部
    strategy_type = Column(String(40), nullable=False)
    skill_key = Column(String(60), default="")  # 细分键（方向/共振等）
    skill_name = Column(String(80), default="")  # 能力名（人话）
    description = Column(Text, default="")
    criteria = Column(Text, default="{}")  # 判定标准 JSON（阈值等）
    sample_count = Column(Integer, default=0)
    win_rate_1d = Column(Float)
    win_rate_3d = Column(Float)
    hit_rate_3d = Column(Float)  # 达标率（3日≥3%）
    avg_3d = Column(Float)
    status = Column(String(10), default="观察")  # 强化/稳定/观察/淘汰
    weight = Column(Float, default=1.0)  # 选股加成权重
    last_updated = Column(String(19), default="")
