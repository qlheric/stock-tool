"""动量类指标：MACD / KDJ / RSI（通达信口径）。

2026-08-28：MACD 改用 pandas-ta-classic（标准 EMA 口径，与原实现一致）；
KDJ/RSI 保留自实现（通达信递归 SMA 口径，pandas-ta 无对应实现）。
"""
import numpy as np
import pandas as pd

import pandas_ta_classic as ta

from app.indicators.smooth import sma_tdx


def add_macd(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """MACD（pandas-ta ema 组装，通达信柱口径 2*(DIF-DEA)）：
    DIF = EMA(fast) - EMA(slow)；DEA = EMA(DIF, signal)；MACD柱 = 2 * (DIF - DEA)
    """
    close = df["close"]
    ema_fast = ta.ema(close, length=fast, sma=False)
    ema_slow = ta.ema(close, length=slow, sma=False)
    # 样本行数 < 慢周期(26) 时 pandas-ta 返回 None，需守卫置 NaN（同 overlap._col_or_nan 语义）
    if ema_fast is None or ema_slow is None:
        dif = pd.Series(np.nan, index=df.index)
    else:
        dif = ema_fast - ema_slow
    dea_raw = ta.ema(dif, length=signal, sma=False)
    dea = dea_raw if dea_raw is not None else pd.Series(np.nan, index=df.index)
    df["macd_dif"] = dif.to_numpy()
    df["macd_dea"] = dea.to_numpy()
    df["macd"] = (2 * (dif - dea)).to_numpy()
    return df


def add_kdj(df: pd.DataFrame, n: int = 9, m1: int = 3, m2: int = 3) -> pd.DataFrame:
    """KDJ（通达信口径）：
    RSV = (CLOSE - LLV(LOW,N)) / (HHV(HIGH,N) - LLV(LOW,N)) * 100
    K = SMA(RSV, M1, 1)；D = SMA(K, M2, 1)；J = 3K - 2D
    """
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    n_ = len(close)

    rsv = np.full(n_, np.nan)
    for i in range(n_):
        if i < n - 1 or np.isnan(high[max(0, i - n + 1) : i + 1]).any():
            continue
        hh = np.max(high[i - n + 1 : i + 1])
        ll = np.min(low[i - n + 1 : i + 1])
        rsv[i] = (close[i] - ll) / (hh - ll) * 100 if hh != ll else 50.0

    k = sma_tdx(rsv, m1)
    d = sma_tdx(k, m2)
    df["kdj_k"] = k
    df["kdj_d"] = d
    df["kdj_j"] = 3 * k - 2 * d
    return df


def add_rsi(df: pd.DataFrame, periods: list[int] | None = None) -> pd.DataFrame:
    """RSI（通达信口径）：
    RSI(N) = SMA(MAX(CLOSE-LC,0), N, 1) / SMA(ABS(CLOSE-LC), N, 1) * 100
    """
    close = df["close"].to_numpy()
    diff = np.full(len(close), np.nan)
    for i in range(1, len(close)):
        if np.isnan(close[i]) or np.isnan(close[i - 1]):
            continue
        diff[i] = close[i] - close[i - 1]

    for n in periods or [6, 14]:
        up = np.where(np.isnan(diff), np.nan, np.maximum(diff, 0))
        down = np.where(np.isnan(diff), np.nan, np.abs(diff))
        up_sma = sma_tdx(up, n)
        down_sma = sma_tdx(down, n)
        with np.errstate(divide="ignore", invalid="ignore"):
            rsi = np.where(down_sma == 0, 100.0, up_sma / down_sma * 100)
        df[f"rsi{n}"] = rsi
    return df
