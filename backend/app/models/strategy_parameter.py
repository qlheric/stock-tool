"""策略因子参数进化模型：进化出的最优因子参数（终极进化：指标参数 → 胜率达标）。

闭环：已发生选股记录（回填 1/3/5 日实际表现）→ 参数进化引擎对历史数据回放
（不同参数组合在历史交易日的命中与后续表现）→ 提炼"当前环境下胜率最高的参数组合"
→ 下发选股功能（选股器/早盘宝/尾盘宝读取）→ 下一轮选股用进化参数。
"""
from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class StrategyParameter(Base):
    """策略因子参数进化结果表：环境 × 板块 × 策略 → 最优参数组合 + 验证胜率。

    两级架构（2026-08-28）：board='全部' 为跨板块总参数（L2），board=<板块> 为板块级参数（L1）。
    """

    __tablename__ = "strategy_parameter"
    __table_args__ = (
        UniqueConstraint("environment", "board", "strategy_type", name="uq_param_env_board_strategy"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    environment = Column(String(10), nullable=False, default="全部")  # 牛/熊/震荡/全部
    board = Column(String(40), nullable=False, default="全部")  # 板块（'全部' = L2 总参数）
    strategy_type = Column(String(40), nullable=False)  # screener_breakout / morning / tail ...
    params = Column(Text, default="{}")  # 最优参数 JSON，如 {"rsi_oversold": {"threshold": 25}}
    default_params = Column(Text, default="{}")  # 默认参数（未进化时的基线）
    sample_count = Column(Integer, default=0)  # 验证样本数
    win_rate_3d = Column(Float)  # 该参数下 3 日胜率
    hit_rate_3d = Column(Float)  # 该参数下 3 日达标率
    avg_3d = Column(Float)  # 平均 3 日收益
    updated_round = Column(Integer, default=0)  # 第几轮进化更新的
    last_updated = Column(String(19), default="")
