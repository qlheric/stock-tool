"""波动率指标：ATR。"""
import numpy as np
import pandas as pd

from app.indicators.smooth import sma_tdx


def add_atr(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    """ATR（平均真实波幅，通达信口径）：
    TR = MAX(H-L, |H-C'|, |L-C'|)
    ATR = SMA(TR, N, 1)
    """
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    n_ = len(close)

    tr = np.full(n_, np.nan)
    for i in range(n_):
        if i == 0:
            tr[i] = high[i] - low[i]
            continue
        if np.isnan(high[i]) or np.isnan(low[i]) or np.isnan(close[i - 1]):
            continue
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))

    df["atr"] = sma_tdx(tr, n)
    return df
