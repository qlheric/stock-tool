"""量能指标：量比 / OBV。

2026-08-28：OBV 改用 pandas-ta-classic（标准口径）；量比保留自实现（日线近似口径，pandas-ta 无对应）。
"""
import numpy as np
import pandas as pd

import pandas_ta_classic as ta


def add_volume_ratio(df: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    """量比：当日每分钟均量 / 过去 N 日每分钟均量。

    简化实现（日线口径）：当日成交量 / 前 N 日平均成交量。
    注意：严格的盘中量比使用分钟数据，这里提供日线近似。
    """
    vol = df["vol"].to_numpy()
    out = np.full(len(vol), np.nan)
    for i in range(n, len(vol)):
        window = vol[i - n : i]
        if np.isnan(window).any() or np.isnan(vol[i]):
            continue
        avg = np.mean(window)
        out[i] = vol[i] / avg if avg > 0 else np.nan
    df["vol_ratio"] = out
    return df


def add_obv(df: pd.DataFrame) -> pd.DataFrame:
    """OBV（能量潮）：价格涨加量，跌减量（pandas-ta obv）。"""
    df["obv"] = ta.obv(df["close"], df["vol"]).to_numpy()
    return df
