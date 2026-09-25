"""量化交易引擎（组合级回测 / 模拟盘 / 未来实盘共用一条纯函数流水线）。

设计来源（2026-09-22 五库审计，全部 A 股口径改造）：
- 信号统一 + abstain 哨兵：ai-hedge-fund models.py / llm_agent.py
- REVIEW 哨兵 + point-in-time：TradingAgents rating.py / memory.py
- A 股规则引擎：Vibe-Trading engines/china_a.py
- 组合构建 + 风险硬钳 + 执行：ai-hedge-fund construction.py / limits.py / execution.py
- 不可变账本：AI-Trader rewards.py + daily_stock_analysis decision_signal_service.py

核心纪律：引擎核心是纯函数，不 import SessionLocal。回测喂历史数据、模拟盘喂实时数据、
未来实盘喂真实成交，同一条代码路径。
"""

from app.quant.signal import Direction, Signal, REVIEW, abstain, from_confidence  # noqa: F401
from app.quant.ledger import Ledger, LedgerEntry, LedgerError, Position  # noqa: F401

__all__ = [
    "Direction", "Signal", "REVIEW", "abstain", "from_confidence",
    "Ledger", "LedgerEntry", "LedgerError", "Position",
]
