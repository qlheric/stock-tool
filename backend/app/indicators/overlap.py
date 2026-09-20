"""均线类指标：MA / EMA / BOLL。

约定：输入为 pandas DataFrame（至少含 close），函数向 df 追加新列并返回。
2026-08-28：MA/EMA/BOLL 改用 pandas-ta-classic（成熟库，减少自实现 bug 风险）；
BOLL 用 ddof=1 保持与原有"通达信样本标准差"口径一致。KDJ/RSI/ATR 仍自实现（通达信递归口径）。

🔴 2026-09-16（P1 单 `20260916-2155`）：**样本行数 < 周期时 pandas-ta 返回 `None`**，
`None.to_numpy()` 抛 `AttributeError: 'NoneType' object has no attribute 'to_numpy'`
（实测：`600000.SH` 在 `kline_daily` 仅 **26 行** ⇒ `ta.sma(length=250)` = `None`；
边界实测 `rows=249 → None` / `rows=250 → Series`，`bbands` 同族 `rows=19 → None` / `rows=20 → DataFrame`）。
该异常在下游伪装成"回测某策略失败"这类无关故障，且把「该周期无定义」的**正确语义**（NaN）
变成了整条调用链失败 ⇒ 本模块统一加 `_col_or_nan` 守卫，置 NaN 而非抛出。
NaN 由 `backtest_service._IndicatorRowProxy` 统一转 `None`，与既有缺值口径一致。
"""
import logging

import numpy as np
import pandas as pd

import pandas_ta_classic as ta

logger = logging.getLogger(__name__)

MA_PERIODS = [5, 10, 20, 60, 120, 250]
EMA_PERIODS = [12, 26]


def _col_or_nan(col, n_rows: int):
    """取列 ndarray；pandas-ta 因样本不足返回 None 时，置 NaN（不是异常）。"""
    if col is None:
        return np.full(n_rows, np.nan)
    return col.to_numpy()


def add_ma(df: pd.DataFrame, periods: list[int] | None = None) -> pd.DataFrame:
    """简单移动平均线 MA5/MA10/MA20/MA60/MA120/MA250（pandas-ta sma）。"""
    missing: list[int] = []
    for n in periods or MA_PERIODS:
        col = ta.sma(df["close"], length=n)
        if col is None:
            missing.append(n)
        df[f"ma{n}"] = _col_or_nan(col, len(df))
    if missing:
        # 可 grep 的理由行：样本不足 ⇒ 该周期无定义（数据史短，不是故障）
        logger.warning("指标 add_ma 置 NaN（样本不足）：本股仅 %d 行，周期 %s", len(df), missing)
    return df


def add_ema(df: pd.DataFrame, periods: list[int] | None = None) -> pd.DataFrame:
    """指数移动平均 EMA12/EMA26（pandas-ta ema，sma=False 首值种子口径与原实现一致）。"""
    for n in periods or EMA_PERIODS:
        df[f"ema{n}"] = _col_or_nan(ta.ema(df["close"], length=n, sma=False), len(df))
    return df


def add_boll(df: pd.DataFrame, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    """布林带：中轨 MA20，上下轨 ±2σ（pandas-ta bbands，ddof=1 保持通达信样本标准差口径）。"""
    bb = ta.bbands(df["close"], length=n, std=k, ddof=1)
    if bb is None:
        # 可 grep 的理由行：样本不足（rows < n）⇒ 布林带无定义
        logger.warning("指标 add_boll 置 NaN（样本不足）：本股仅 %d 行，周期 %d", len(df), n)
        df["boll_mid"] = df["boll_upper"] = df["boll_lower"] = np.nan
        return df
    # 列序：BBL(下轨) / BBM(中轨) / BBU(上轨) / BBB
    df["boll_mid"] = bb.iloc[:, 1].to_numpy()
    df["boll_upper"] = bb.iloc[:, 2].to_numpy()
    df["boll_lower"] = bb.iloc[:, 0].to_numpy()
    return df
