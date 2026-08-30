"""腾讯 qt 实时行情适配器（指数+个股，2s 滚动用，HTTP 轻量）。

接口：https://qt.gtimg.cn/q=<codes>（GBK 编码，88 字段 ~ 分隔，指数与个股同构）
关键字段索引：1名称 2代码(6位) 3现价 4昨收 30时间 31涨跌额 32涨跌幅%
实测（2026-08-15）：一次请求可混合指数+个股，约 50ms。
"""
import urllib.request

from app.collectors.base import BaseAdapter, retry
from app.collectors.tencent_kline_adapter import market_prefix
from app.core.logging import get_logger

logger = get_logger("tencent_quote", "data")


def parse_qt_line(key: str, value: str) -> dict | None:
    """腾讯 qt 行 → {symbol, name, close, pre_close, pct_chg, change, time, open, high, low, volume, amount}。"""
    parts = value.split("~")
    if len(parts) < 33:
        return None

    def _f(v: str):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    code6 = parts[2].strip()
    if not code6 or not code6.isdigit():
        return None
    return {
        "symbol": code6,
        "key": key,  # v_ 后的原始代码（sh600519）
        "name": parts[1].strip(),
        "close": _f(parts[3]),
        "pre_close": _f(parts[4]),
        "open": _f(parts[5]),
        "volume": _f(parts[36]) if len(parts) > 36 else None,  # 手
        "amount": _f(parts[37]) if len(parts) > 37 else None,  # 万元
        "time": parts[30].strip(),
        "change": _f(parts[31]),
        "pct_chg": _f(parts[32]),
        "high": _f(parts[33]) if len(parts) > 33 else None,
        "low": _f(parts[34]) if len(parts) > 34 else None,
    }


def normalize_code(code: str) -> str:
    """6 位代码 → 带市场前缀（000001→sz000001 个股；6 开头→sh）。"""
    c = code.strip().lower()
    if c[:2] in ("sh", "sz", "bj"):
        return c
    return f"{market_prefix(c)}{c}"


class TencentQuoteAdapter(BaseAdapter):
    name = "tencent_quote"

    def __init__(self, rate_limit_interval: float = 0.1):
        super().__init__(rate_limit_interval=rate_limit_interval)

    @retry(max_tries=2)
    def get_quotes(self, codes: list[str]) -> list[dict]:
        """批量实时行情。codes 可为 6 位或带 sh/sz/bj 前缀。"""
        if not codes:
            return []
        self._throttle()
        normalized = [normalize_code(c) for c in codes]
        url = "https://qt.gtimg.cn/q=" + ",".join(normalized)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            text = resp.read().decode("gbk", errors="replace")
        quotes = []
        for line in text.splitlines():
            if '="' not in line:
                continue
            key, _, val = line.partition('="')
            key = key.replace("v_", "").strip()
            q = parse_qt_line(key, val.rstrip('";').strip())
            if q and q["close"] is not None:
                quotes.append(q)
        return quotes
