"""策略自我进化中枢模型：按天/环境/板块汇总所有选股策略，提炼终极策略并下发权重。

闭环（循环迭代进化）：
1. 每日各选股功能生成（早盘宝/尾盘宝/选股器5策略/行业精选/微龙/A杀反抽/明日关注/建仓候选）
   → strategy_evolution 按天记录（含环境/板块快照）
2. 后续交易日回填 1/3/5 日涨跌 → 胜率验证
3. master_strategy 中枢：按 环境×板块×策略 分组聚合胜率/达标率/收益 → 提炼"终极策略"
4. strategy_skill_weight：把终极策略提炼为各选股功能可读的权重加成 → 返回下一轮选股
5. evolution_round：记录每轮进化快照（技能状态/权重调整/胜率变化）→ 证明循环迭代
"""
from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class MasterStrategy(Base):
    """终极策略中枢：按 环境×板块×策略 聚合的胜率表现（知识库）。

    回答两个问题：
    - 当前环境下哪个策略有效（环境×策略）
    - 哪个板块适合哪个策略（环境×板块×策略）
    """

    __tablename__ = "master_strategy"
    __table_args__ = (
        UniqueConstraint("environment", "board", "strategy_type", name="uq_master_env_board_strategy"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    environment = Column(String(10), nullable=False, default="全部")  # 牛/熊/震荡/全部
    board = Column(String(30), nullable=False, default="全部")  # 行业板块 / 全部
    strategy_type = Column(String(40), nullable=False)  # morning/tail/screener_xxx/industry/...
    sample_count = Column(Integer, default=0)
    win_rate_1d = Column(Float)
    win_rate_3d = Column(Float)
    hit_rate_3d = Column(Float)  # 达标率（3日≥3%）
    avg_3d = Column(Float)
    avg_5d = Column(Float)
    status = Column(String(10), default="观察")  # 强化/稳定/观察/淘汰
    weight = Column(Float, default=1.0)  # 终极权重（下发选股）
    advice = Column(Text, default="")  # 人话建议
    last_updated = Column(String(19), default="")


class StrategySkillWeight(Base):
    """策略权重下发表：各选股功能从这读取当前环境的加成权重（闭环返回机制）。

    两级架构（2026-08-28，b18/b19）：
    - L1 板块级：environment × board × strategy_type（板块内单独进化权重）
    - L2 总兜底：environment × '全部' × strategy_type（跨板块总权重，回退链兜底层）
    选股功能读取回退链：板块级 → 总兜底(全部) → 默认 1.0。
    morning 能力维度（morning_dim:xx）挂在 strategy_type 上，board='全部'。
    """

    __tablename__ = "strategy_skill_weight"
    __table_args__ = (
        UniqueConstraint("environment", "board", "strategy_type", name="uq_weight_env_board_strategy"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    environment = Column(String(10), nullable=False, default="全部")
    board = Column(String(40), nullable=False, default="全部")  # 板块（'全部' = L2 总兜底）
    strategy_type = Column(String(40), nullable=False)
    weight = Column(Float, default=1.0)  # 实际应用权重（强化1.3/稳定1.0/观察0.8/淘汰0.3）
    status = Column(String(10), default="观察")
    sample_count = Column(Integer, default=0)
    win_rate_3d = Column(Float)
    updated_round = Column(Integer, default=0)  # 第几轮进化更新的
    last_updated = Column(String(19), default="")


class EvolutionRound(Base):
    """进化迭代记录：每轮进化的快照（证明循环迭代：上轮→本轮调整→下轮胜率）。"""

    __tablename__ = "evolution_round"
    __table_args__ = (
        UniqueConstraint("round_no", name="uq_evol_round_no"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    round_no = Column(Integer, nullable=False)  # 第几轮
    trade_date = Column(String(10), nullable=False)  # 本轮日期
    environment = Column(String(10), default="")  # 本轮环境
    total_records = Column(Integer, default=0)  # 累计样本
    filled_records = Column(Integer, default=0)  # 已回填
    skill_stats = Column(Text, default="{}")  # 技能分布 JSON {强化:n, 稳定:n, 观察:n, 淘汰:n}
    strategy_summary = Column(Text, default="{}")  # 各策略胜率 JSON
    weight_changes = Column(Text, default="{}")  # 权重调整 JSON
    note = Column(Text, default="")  # 本轮结论（人话）
    created_at = Column(String(19), default="")
