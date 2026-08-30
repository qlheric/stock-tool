"""指数服务：指数 K 线数据（新浪）与指数信息。

指数代码映射（新浪 sh/sz 前缀 + 6位）：
sh000001 上证指数 | sz399001 深证成指 | sz399006 创业板指
sh000688 科创50 | sh000300 沪深300 | sh000016 上证50 | sh000905 中证500
"""
import datetime as dt

import pandas as pd

from app.collectors.base import retry
from app.core.logging import get_logger
from app.indicators import compute_all

logger = get_logger("index_service", "data")

# 新浪指数代码 -> 展示名
INDEX_MAP = {
    "000001": {"sina": "sh000001", "name": "上证指数", "suffix": "SH"},
    "399001": {"sina": "sz399001", "name": "深证成指", "suffix": "SZ"},
    "399006": {"sina": "sz399006", "name": "创业板指", "suffix": "SZ"},
    "000688": {"sina": "sh000688", "name": "科创50", "suffix": "SH"},
    "000300": {"sina": "sh000300", "name": "沪深300", "suffix": "SH"},
    "000016": {"sina": "sh000016", "name": "上证50", "suffix": "SH"},
    "000905": {"sina": "sh000905", "name": "中证500", "suffix": "SH"},
}

# 展示指数列表（主页卡片）
MAIN_INDEXES = ["000001", "399001", "399006", "000688", "000300", "000016", "000905"]

# 指标列（与前端 IndicatorRow 字段对应）
INDICATOR_KEYS = [
    "ma5", "ma10", "ma20", "ma60",
    "ema12", "ema26",
    "boll_mid", "boll_upper", "boll_lower",
    "macd_dif", "macd_dea", "macd",
    "kdj_k", "kdj_d", "kdj_j",
    "rsi6", "rsi14",
    "atr", "vol_ratio", "obv",
]


def index_info(code: str) -> dict | None:
    """按 6 位代码返回指数信息。"""
    info = INDEX_MAP.get(code)
    if info is None:
        return None
    return {"code": code, "name": info["name"], "sina": info["sina"]}


def _resample(df: pd.DataFrame, period: str) -> pd.DataFrame:
    """日线 → 周线/月线聚合（通达信口径）。"""
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    if period == "daily":
        return df.reset_index(drop=True)
    rule = {"weekly": "W-FRI", "monthly": "ME"}.get(period)
    if rule is None:
        return df.reset_index(drop=True)
    out = (
        df.set_index("date")
        .resample(rule)
        .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        .dropna(subset=["close"])
        .reset_index()
    )
    return out


@retry(max_tries=3)
def get_index_kline(code: str, days: int = 250, period: str = "daily") -> dict | None:
    """指数 K 线（新浪 stock_zh_index_daily），支持日/周/月，附带技术指标。

    返回 {info, klines, indicators, ts}；
    klines 含 trade_date/open/high/low/close/vol/pct_chg；
    indicators 含 trade_date + 各指标列（与前端 IndicatorRow 一致）。
    """
    import akshare as ak

    info = INDEX_MAP.get(code)
    if info is None:
        return None

    raw = ak.stock_zh_index_daily(symbol=info["sina"])
    if raw is None or raw.empty:
        return None

    df = _resample(raw.copy(), period)
    if df is None or df.empty:
        return None

    # 先算指标（需要足够历史，指标在尾部才准确），再取最近 N 根
    df["vol"] = df["volume"] / 100.0
    ind = compute_all(df)
    ind = ind.tail(days).reset_index(drop=True)

    klines = []
    indicators = []
    prev_close = None
    for _, row in ind.iterrows():
        d = str(row["date"])[:10]
        close = float(row["close"])
        klines.append(
            {
                "trade_date": d,
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": close,
                "vol": float(row["vol"]),
                "pct_chg": round((close / prev_close - 1) * 100, 2) if prev_close else None,
            }
        )
        ind_row = {"trade_date": d}
        for key in INDICATOR_KEYS:
            v = row.get(key)
            ind_row[key] = None if v is None or pd.isna(v) else round(float(v), 4)
        indicators.append(ind_row)
        prev_close = close

    return {
        "info": {"code": code, "name": info["name"], "period": period},
        "klines": klines,
        "indicators": indicators,
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
    }
