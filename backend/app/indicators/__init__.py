"""指标计算统一入口。

用法：传入日K DataFrame（date/open/high/low/close/vol/amount），
返回追加了全部指标列的新 DataFrame。

指标清单（通达信口径）：
- 均线: MA5/10/20/60/120/250, EMA12/26, BOLL(20,2)
- 动量: MACD(DIF/DEA/柱), KDJ(9,3,3), RSI6/RSI14
- 波动: ATR14
- 量能: 量比(5日), OBV
"""
import pandas as pd

from app.indicators.momentum import add_kdj, add_macd, add_rsi
from app.indicators.overlap import add_boll, add_ema, add_ma
from app.indicators.volatility import add_atr
from app.indicators.volume import add_obv, add_volume_ratio

# 指标列清单（用于查询/展示/落库）
INDICATOR_COLUMNS = [
    "ma5", "ma10", "ma20", "ma60", "ma120", "ma250",
    "ema12", "ema26",
    "boll_mid", "boll_upper", "boll_lower",
    "macd_dif", "macd_dea", "macd",
    "kdj_k", "kdj_d", "kdj_j",
    "rsi6", "rsi14",
    "atr",
    "vol_ratio", "obv",
]


def compute_all(df: pd.DataFrame) -> pd.DataFrame:
    """对日K DataFrame 计算全部指标。输入须含 close/high/low/vol 列。"""
    out = df.copy()
    add_ma(out)
    add_ema(out)
    add_boll(out)
    add_macd(out)
    add_kdj(out)
    add_rsi(out)
    add_atr(out)
    add_volume_ratio(out)
    add_obv(out)
    return out
