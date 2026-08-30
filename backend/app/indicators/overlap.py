"""均线类指标：MA / EMA / BOLL。

约定：输入为 pandas DataFrame（至少含 close），函数向 df 追加新列并返回。
2026-08-28：MA/EMA/BOLL 改用 pandas-ta-classic（成熟库，减少自实现 bug 风险）；
BOLL 用 ddof=1 保持与原有"通达信样本标准差"口径一致。KDJ/RSI/ATR 仍自实现（通达信递归口径）。
"""
import pandas as pd

import pandas_ta_classic as ta

MA_PERIODS = [5, 10, 20, 60, 120, 250]
EMA_PERIODS = [12, 26]


def add_ma(df: pd.DataFrame, periods: list[int] | None = None) -> pd.DataFrame:
    """简单移动平均线 MA5/MA10/MA20/MA60/MA120/MA250（pandas-ta sma）。"""
    for n in periods or MA_PERIODS:
        df[f"ma{n}"] = ta.sma(df["close"], length=n).to_numpy()
    return df


def add_ema(df: pd.DataFrame, periods: list[int] | None = None) -> pd.DataFrame:
    """指数移动平均 EMA12/EMA26（pandas-ta ema，sma=False 首值种子口径与原实现一致）。"""
    for n in periods or EMA_PERIODS:
        df[f"ema{n}"] = ta.ema(df["close"], length=n, sma=False).to_numpy()
    return df


def add_boll(df: pd.DataFrame, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    """布林带：中轨 MA20，上下轨 ±2σ（pandas-ta bbands，ddof=1 保持通达信样本标准差口径）。"""
    bb = ta.bbands(df["close"], length=n, std=k, ddof=1)
    # 列序：BBL(下轨) / BBM(中轨) / BBU(上轨) / BBB
    df["boll_mid"] = bb.iloc[:, 1].to_numpy()
    df["boll_upper"] = bb.iloc[:, 2].to_numpy()
    df["boll_lower"] = bb.iloc[:, 0].to_numpy()
    return df
