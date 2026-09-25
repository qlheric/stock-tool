"""统一选股信号模型（量化引擎地基①）。

设计抄 ai-hedge-fund `hedge_fund/models.py:14-27` 的 Signal + TradingAgents
`agents/utils/rating.py:31` 的 REVIEW 哨兵，按 A 股口径落地。

核心语义（三处，都是防"胜率/信号会骗人"）：
- `value ∈ [-1, +1]`：多空方向 × 置信度（sign × confidence/100），原始 confidence 留 metadata。
- `abstained`：数据/解析失败 ⇒ 无观点，组合阶段从分子分母同时剔除（≠ 中性票）。
- `REVIEW`：评级解析不出 ⇒ 显式标记不可读，绝不伪造 Hold 放行。
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Direction(str, Enum):
    """方向。A 股无个股做空，当前策略只用 LONG；SHORT 留给未来对冲接口。"""

    LONG = "long"
    SHORT = "short"
    FLAT = "flat"


class Signal(BaseModel):
    """统一选股信号。早盘/尾盘/综合/微龙/反弹等策略输出都适配成它。"""

    model_name: str                        # 来源策略，如 morning / tail / screener_breakout
    ts_code: str                           # A 股代码，如 600519.SH
    date: str                              # as-of 交易日 YYYY-MM-DD（只用该日及之前信息）
    value: float = Field(ge=-1.0, le=1.0)  # 多空方向×置信度 [-1,1]
    reasoning: str = ""                    # 一句话理由（可审计）
    components: dict[str, float] = Field(default_factory=dict)  # 量化分解（可选）
    metadata: dict[str, Any] = Field(default_factory=dict)      # 含 abstained/confidence 等

    @property
    def direction(self) -> Direction:
        """由 value 符号推导方向。abstained（value=0）⇒ FLAT。"""
        if self.metadata.get("abstained"):
            return Direction.FLAT
        if self.value > 0:
            return Direction.LONG
        if self.value < 0:
            return Direction.SHORT
        return Direction.FLAT

    @property
    def confidence(self) -> float:
        """置信度（0~1）。abstained ⇒ 0。"""
        if self.metadata.get("abstained"):
            return 0.0
        return abs(self.value)

    @property
    def is_abstained(self) -> bool:
        return bool(self.metadata.get("abstained"))


def abstain(model_name: str, ts_code: str, date: str, reason: str = "") -> Signal:
    """构造「无观点」信号哨兵。数据缺失/解析失败时用，组合阶段会被剔除。

    抄 ai-hedge-fund `signals/llm_agent.py:180-188`：LLM/解析失败返回 abstained=True，
    而不是伪造 value=0 的中性票。
    """
    return Signal(
        model_name=model_name,
        ts_code=ts_code,
        date=date,
        value=0.0,
        reasoning=reason,
        metadata={"abstained": True, "reason": reason},
    )


# 评级解析哨兵（抄 TradingAgents `agents/utils/rating.py:31`）：
# 解析不出评级时返回此值，而非伪造 Hold。
REVIEW = "REVIEW"


def from_confidence(
    model_name: str,
    ts_code: str,
    date: str,
    direction: int,
    confidence: float,
    reasoning: str = "",
    components: dict[str, float] | None = None,
) -> Signal:
    """由方向(+1/-1)与置信度(0~100 或 0~1)构造 Signal，value = sign × confidence。

    confidence 原始值保留在 metadata（抄 ai-hedge-fund `signals/llm_agent.py:131-160`），
    可追溯。
    """
    conf = confidence / 100.0 if confidence > 1 else confidence
    conf = max(0.0, min(1.0, conf))
    value = float(direction) * conf
    return Signal(
        model_name=model_name,
        ts_code=ts_code,
        date=date,
        value=value,
        reasoning=reasoning,
        components=components or {},
        metadata={"confidence": confidence, "direction": direction},
    )
