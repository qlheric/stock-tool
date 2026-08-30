"""全局常量与枚举（后续步骤逐步充实）。"""
from enum import Enum


class Market(str, Enum):
    SH = "SH"  # 上海
    SZ = "SZ"  # 深圳
    BJ = "BJ"  # 北京


class Freq(str, Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    MIN1 = "1"
    MIN5 = "5"
    MIN15 = "15"
    MIN30 = "30"
    MIN60 = "60"


class Direction(str, Enum):
    BUY = "buy"
    SELL = "sell"
    HOLD = "hold"
