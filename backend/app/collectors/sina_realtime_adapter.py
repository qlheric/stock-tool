"""新浪实时行情适配器：美股指数 / 港股指数（HTTP，随开盘实时滚动）。

接口：https://hq.sinajs.cn/list=<codes>（需 Referer: finance.sina.com.cn，GBK 编码）
- 美股 gb_$dji/ixic/inx 字段：0名称 1现价 2涨跌幅% 3数据时间 4涨跌额
- 港股 hkHSI 等字段：1名称 6现价 7涨跌额 8涨跌幅%
实测（2026-08-15）：实时返回，含北京时间戳。
"""
import urllib.request

from app.collectors.base import BaseAdapter, retry
from app.core.logging import get_logger

logger = get_logger("sina_realtime", "data")

# 内部 item_code（与 MarketDaily 对齐）→ 新浪实时代码
US_INDEX_CODES = {"sp500": "gb_$inx", "nasdaq": "gb_$ixic", "dow": "gb_$dji"}
HK_INDEX_CODES = {"hsci": "hkHSI", "hstech": "hkHSTECH"}


def _f(v: str) -> float | None:
    try:
        if v in ("", "--"):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_gb(line: str) -> dict | None:
    """美股指数行 → {name, close, change, pct_chg, time}。"""
    parts = line.split(",")
    if len(parts) < 5:
        return None
    return {
        "name": parts[0].strip(),
        "close": _f(parts[1]),
        "pct_chg": _f(parts[2]),
        "time": parts[3].strip(),
        "change": _f(parts[4]),
    }


def parse_hk(line: str) -> dict | None:
    """港股指数行 → {name, close, change, pct_chg, time}。"""
    parts = line.split(",")
    if len(parts) < 9:
        return None
    return {
        "name": parts[1].strip(),
        "close": _f(parts[6]),
        "change": _f(parts[7]),
        "pct_chg": _f(parts[8]),
        "time": f"{parts[16]} {parts[17]}" if len(parts) > 17 else "",
    }


def parse_ashare(key: str, line: str) -> dict | None:
    """A股指数/个股行（腾讯行情备用源）→ {symbol, key, name, close, pre_close, open, high, low, volume, amount, change, pct_chg, time}。

    新浪 hq A股 34 字段：0名称 1今开 2昨收 3最新 4最高 5最低 6竞买 7竞卖 8成交量(股) 9成交额(元) 30日期 31时间。
    行内无涨跌/涨跌幅字段（32 为占位），一律由 最新-昨收 计算。
    """
    parts = line.split(",")
    if len(parts) < 10:
        return None
    close = _f(parts[3])
    if close is None:
        return None
    pre = _f(parts[2])
    change = None
    pct = None
    if pre:
        change = close - pre
        pct = change / pre * 100
    t = parts[30].strip() if len(parts) > 30 else ""
    if len(parts) > 31 and parts[31].strip():
        t = f"{t} {parts[31].strip()}"
    vol = _f(parts[8])
    amt = _f(parts[9])
    return {
        "symbol": key[2:] if key[:2] in ("sh", "sz", "bj") else key,
        "key": key,
        "name": parts[0].strip(),
        "close": close,
        "pre_close": pre,
        "open": _f(parts[1]),
        "high": _f(parts[4]),
        "low": _f(parts[5]),
        "volume": (vol / 100) if vol is not None else None,     # 股 → 手（对齐腾讯主源单位）
        "amount": (amt / 10000) if amt is not None else None,   # 元 → 万元（对齐腾讯主源单位）
        "time": t,
        "change": change,
        "pct_chg": pct,
        "source": "sina_hq",
    }


class SinaRealtimeAdapter(BaseAdapter):
    name = "sina_realtime"

    def __init__(self, rate_limit_interval: float = 0.5):
        super().__init__(rate_limit_interval=rate_limit_interval)

    @retry(max_tries=2)
    def _fetch(self, codes: list[str]) -> dict[str, str]:
        """批量拉取并返回 {代码: 逗号分隔值串}。"""
        self._throttle()
        url = "https://hq.sinajs.cn/list=" + ",".join(codes)
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://finance.sina.com.cn/",
        })
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("gbk", errors="replace")
        result: dict[str, str] = {}
        for line in text.splitlines():
            if '="' not in line:
                continue
            key, _, val = line.partition('="')
            key = key.replace("var hq_str_", "").strip()
            result[key] = val.rstrip('";').strip()
        return result

    def get_index_quotes(self) -> dict:
        """美股+港股指数实时行情 → {item_code: {name, close, change, pct_chg, time}}。"""
        codes = list(US_INDEX_CODES.values()) + list(HK_INDEX_CODES.values())
        raw = self._fetch(codes)
        out: dict[str, dict] = {}
        for item_code, sina_code in {**US_INDEX_CODES, **HK_INDEX_CODES}.items():
            line = raw.get(sina_code)
            if not line:
                continue
            parsed = parse_gb(line) if sina_code.startswith("gb_") else parse_hk(line)
            if parsed and parsed["close"] is not None:
                parsed["item_code"] = item_code
                parsed["source"] = "realtime"
                out[item_code] = parsed
        return out

    def get_ashare_quotes(self, codes: list[str]) -> list[dict]:
        """A股指数/个股实时行情（腾讯 qt 的备用源，hq.sinajs.cn）。

        codes 需带市场前缀（sh000001 / sz399001 / sh600519）。
        """
        if not codes:
            return []
        raw = self._fetch(codes)
        out: list[dict] = []
        for key, line in raw.items():
            if not line:
                continue
            q = parse_ashare(key, line)
            if q:
                out.append(q)
        return out
