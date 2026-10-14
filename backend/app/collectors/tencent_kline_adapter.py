"""腾讯前复权日K 适配器（HTTP，不封 IP —— mootdx 通达信协议的理想替代）。

接口：web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={prefix}{symbol},day,,,{count},qfq
返回 qfqday 行格式：[日期, 开盘, 收盘, 最高, 最低, 成交量(手)]，前复权。
实测（2026-08-15）：320 条/股票，数据完整，作为新浪日K(stock_zh_a_daily)的应急回补源。
"""
import json
import urllib.request

from app.collectors.base import BaseAdapter, retry
from app.core.logging import get_logger

logger = get_logger("tencent_kline", "data")

# 腾讯日K行字段顺序（截至 2026-08 实测）
_ROW_FIELDS = ("trade_date", "open", "close", "high", "low", "vol")


def market_prefix(symbol: str) -> str:
    """6 位代码 → 腾讯市场前缀（与 akshare_adapter.to_tx_symbol 规则对齐，单一口径）。

    修复：原规则漏北交所 43/83/87/88（会被误判 sz），补齐后两处一致。
    """
    s = symbol.strip().lower()
    if s.startswith(("sh", "sz", "bj")):
        return s[:2]
    if s.startswith(("43", "83", "87", "88", "92", "4", "8")):
        return "bj"
    if s.startswith(("5", "6", "9")):
        return "sh"
    return "sz"


def parse_row(row: list) -> dict | None:
    """腾讯日K行 → 项目 records dict（pct_chg 由调用方按序列算，这里不算）。"""
    if not row or len(row) < 6:
        return None
    trade_date = str(row[0]).strip()
    # 严格 YYYY-MM-DD 校验（"2026/08/14" 长度也为 10，需格式检查）
    if not (len(trade_date) == 10 and trade_date[4] == "-" and trade_date[7] == "-"):
        return None

    def _f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    return {
        "trade_date": trade_date,
        "open": _f(row[1]),
        "close": _f(row[2]),
        "high": _f(row[3]),
        "low": _f(row[4]),
        "vol": _f(row[5]),  # 手
        "amount": None,
        "pct_chg": None,
    }


class TencentKlineAdapter(BaseAdapter):
    name = "tencent_kline"

    def __init__(self, rate_limit_interval: float = 0.2):
        super().__init__(rate_limit_interval=rate_limit_interval)

    @retry(max_tries=2)
    def get_daily_kline(self, symbol: str, count: int = 320) -> list[dict]:
        """前复权日K（升序）。失败抛异常，由调用方降级。"""
        self._throttle()
        url = (
            "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
            f"?param={market_prefix(symbol)}{symbol},day,,,{count},qfq"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())

        code = f"{market_prefix(symbol)}{symbol}"
        klines = (data.get("data") or {}).get(code, {}).get("qfqday") or []
        records = []
        for row in klines:
            rec = parse_row(row)
            if rec:
                records.append(rec)
        # 补 pct_chg（相对前一收盘）
        prev_close = None
        for rec in records:
            if prev_close and rec["close"] is not None:
                rec["pct_chg"] = round((rec["close"] / prev_close - 1) * 100, 2)
            prev_close = rec["close"] if rec["close"] is not None else prev_close
        return records
