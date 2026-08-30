"""指标平滑函数（通达信口径）。

通达信 SMA(X, N, M)：递归平滑，Y = (X*M + Y'*(N-M)) / N，Y' 为前一值。
这是 KDJ/RSI 等指标在中国软件上的标准算法，与国外 Wilder/标准 SMA 不同。

所有函数输入为一维序列（list/numpy），输出为同长度数组，前段为 NaN。
"""
from __future__ import annotations

import numpy as np


def sma_tdx(values, n: int, m: int = 1) -> np.ndarray:
    """通达信 SMA(X, N, M) 递归平滑。

    规则：第一个有效值作为初值；其后 Y = (X*M + Y'*(N-M)) / N。
    前段无效值（NaN）输出 NaN。
    """
    values = np.asarray(values, dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) == 0:
        return out
    prev = 0.0
    initialized = False
    for i, v in enumerate(values):
        if np.isnan(v):
            continue
        if not initialized:
            prev = v
            initialized = True
        else:
            prev = (v * m + prev * (n - m)) / n
        out[i] = prev
    return out


def ema(values, n: int) -> np.ndarray:
    """EMA：标准指数移动平均（alpha = 2/(n+1)）。"""
    values = np.asarray(values, dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) == 0:
        return out
    alpha = 2.0 / (n + 1)
    prev = np.nan
    for i, v in enumerate(values):
        if np.isnan(v):
            continue
        prev = v if np.isnan(prev) else alpha * v + (1 - alpha) * prev
        out[i] = prev
    return out


def ma(values, n: int) -> np.ndarray:
    """简单移动平均。"""
    values = np.asarray(values, dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) < n:
        return out
    cumsum = np.nancumsum(values) if np.isnan(values).any() else np.cumsum(values)
    # 处理前段 NaN：从第一个非 NaN 开始累计
    valid = ~np.isnan(values)
    if not valid.any():
        return out
    first = int(np.argmax(valid))
    for i in range(first + n - 1, len(values)):
        window = values[i - n + 1 : i + 1]
        if np.isnan(window).any():
            continue
        out[i] = np.mean(window)
    return out
