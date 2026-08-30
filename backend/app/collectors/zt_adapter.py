"""B3 涨停四池 + 涨停揭秘 + 同花顺热点 适配器（东财/同花顺，实测可用）。

- get_zt_pool()      东财涨停池（getTopicZTPool）
- get_zb_pool()      东财炸板池（getTopicZBPool，涨停后开板）
- get_dt_pool()      东财跌停池（getTopicDTPool）
- get_yzt_pool()     东财昨日涨停池（getYesterdayZTPool，算晋级率）
- get_ths_limit_up() 同花顺涨停揭秘（涨停原因题材 + 封板质量）
- get_ths_hot()      同花顺当日强势股（题材归因）

防封要求：东财四池串行走 _em_get（_throttle 限流 ≥1.2s + 会话复用 + UA/Referer），
同花顺两接口走 _ths_get（会话复用 + UA）。JSON 键取值一律用 dict.get，禁用中文列名索引。
"""
import datetime as dt

import requests

from app.collectors.base import BaseAdapter, retry
from app.core.logging import get_logger

logger = get_logger("zt_adapter", "data")

# 防封常量：正常浏览器 UA + Referer（东财要求）
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36"
)
_REFERER = "https://quote.eastmoney.com/"
_ZTB_UT = "7eea3edcaed734bea9cbfc24409ed989"

# 东财涨停板行情中心四池 endpoint 模板
_ZT_URL = "https://push2ex.eastmoney.com/{endpoint}"
# 同花顺涨停揭秘 / 热点
_THS_LIMIT_UP_URL = "https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool"
_THS_LIMIT_UP_FIELD = (
    "199112,10,9001,330323,330324,330325,9002,330329,"
    "133971,133970,1968584,3475914,9003,9004"
)


def _f(value) -> float | None:
    """安全转 float，空/占位返回 None。"""
    try:
        if value is None or str(value).strip() in ("", "-", "--", "nan", "NaN"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value) -> int | None:
    """安全转 int，空/占位返回 None。"""
    v = _f(value)
    return int(v) if v is not None else None


def _div1000(value) -> float | None:
    """东财价格字段原始值 ÷1000（原始是 ×1000 整数）。"""
    v = _f(value)
    return v / 1000 if v is not None else None


def _fmt_zt_time(value) -> str:
    """涨停板时间整数 → HH:MM:SS（92500 → 09:25:00，zfill(6) 后切片）。"""
    if value is None:
        return ""
    s = str(value).zfill(6)
    return f"{s[0:2]}:{s[2:4]}:{s[4:6]}"


def _fmt_unix_time(value) -> str:
    """Unix 秒时间戳 → HH:MM:SS（同花顺 first_limit_up_time）。"""
    try:
        return dt.datetime.fromtimestamp(int(value)).strftime("%H:%M:%S")
    except (TypeError, ValueError, OSError):
        return ""


class ZtAdapter(BaseAdapter):
    name = "zt"

    def __init__(self, rate_limit_interval: float = 1.2):
        super().__init__(rate_limit_interval=rate_limit_interval)
        # 复用 HTTP 会话（Keep-Alive），避免每次新建连接触发风控
        self._session = requests.Session()

    def _em_get(self, url: str, params: dict) -> dict:
        """东财 push2ex 统一请求：_throttle 限流 + 会话复用 + UA/Referer。"""
        self._throttle()
        r = self._session.get(
            url,
            params=params,
            headers={"User-Agent": _UA, "Referer": _REFERER},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()

    def _ths_get(self, url: str, params: dict | None = None) -> dict:
        """同花顺统一请求：_throttle 限流 + 会话复用 + UA。"""
        self._throttle()
        r = self._session.get(url, params=params, headers={"User-Agent": _UA}, timeout=10)
        r.raise_for_status()
        return r.json()

    def _em_pool(self, endpoint: str, sort: str, date: str) -> list[dict]:
        """东财涨停板行情中心通用请求（data 为 null = 非交易日 → 返回 []）。"""
        data = self._em_get(
            _ZT_URL.format(endpoint=endpoint),
            {"ut": _ZTB_UT, "dpt": "wz.ztzt", "Pageindex": 0,
             "pagesize": 10000, "sort": sort, "date": date},
        )
        return (data.get("data") or {}).get("pool") or []

    # ---------- 东财四池 ----------

    @retry(max_tries=2)
    def get_zt_pool(self, date: str) -> list[dict]:
        """东财涨停池。date=YYYYMMDD（交易日）。"""
        out = []
        for p in self._em_pool("getTopicZTPool", "fbt:asc", date):
            zttj = p.get("zttj") or {}
            out.append({
                "symbol": str(p.get("c", "")).zfill(6),
                "name": str(p.get("n", "")).strip(),
                "price": _div1000(p.get("p")),
                "pct": _f(p.get("zdp")),
                "amount": _f(p.get("amount")),
                "float_cap": _f(p.get("ltsz")),
                "turnover": _f(p.get("hs")),
                "limit_days": _i(p.get("lbc")),
                "first_seal": _fmt_zt_time(p.get("fbt")),
                "last_seal": _fmt_zt_time(p.get("lbt")),
                "seal_fund": _f(p.get("fund")),
                "break_times": _i(p.get("zbc")),
                "industry": str(p.get("hybk", "")).strip(),
                "zt_days": _i(zttj.get("days")),
                "zt_count": _i(zttj.get("ct")),
            })
        return out

    @retry(max_tries=2)
    def get_zb_pool(self, date: str) -> list[dict]:
        """东财炸板池（涨停后开板）。date=YYYYMMDD。"""
        out = []
        for p in self._em_pool("getTopicZBPool", "fbt:asc", date):
            out.append({
                "symbol": str(p.get("c", "")).zfill(6),
                "name": str(p.get("n", "")).strip(),
                "price": _div1000(p.get("p")),
                "limit_price": _div1000(p.get("ztp")),
                "pct": _f(p.get("zdp")),
                "turnover": _f(p.get("hs")),
                "first_seal": _fmt_zt_time(p.get("fbt")),
                "break_times": _i(p.get("zbc")),
                "amplitude": _f(p.get("zf")),
                "speed": _f(p.get("zs")),
                "industry": str(p.get("hybk", "")).strip(),
            })
        return out

    @retry(max_tries=2)
    def get_dt_pool(self, date: str) -> list[dict]:
        """东财跌停池。date=YYYYMMDD。"""
        out = []
        for p in self._em_pool("getTopicDTPool", "fund:asc", date):
            out.append({
                "symbol": str(p.get("c", "")).zfill(6),
                "name": str(p.get("n", "")).strip(),
                "price": _div1000(p.get("p")),
                "pct": _f(p.get("zdp")),
                "turnover": _f(p.get("hs")),
                "seal_fund": _f(p.get("fund")),
                "last_seal": _fmt_zt_time(p.get("lbt")),
                "dt_days": _i(p.get("days")),
                "open_times": _i(p.get("oc")),
                "industry": str(p.get("hybk", "")).strip(),
            })
        return out

    @retry(max_tries=2)
    def get_yzt_pool(self, date: str) -> list[dict]:
        """东财昨日涨停池（昨涨停今表现，算晋级率）。date=YYYYMMDD。"""
        out = []
        for p in self._em_pool("getYesterdayZTPool", "zs:desc", date):
            out.append({
                "symbol": str(p.get("c", "")).zfill(6),
                "name": str(p.get("n", "")).strip(),
                "price": _div1000(p.get("p")),
                "pct": _f(p.get("zdp")),
                "turnover": _f(p.get("hs")),
                "amplitude": _f(p.get("zf")),
                "speed": _f(p.get("zs")),
                "y_limit_days": _i(p.get("ylbc")),
                "industry": str(p.get("hybk", "")).strip(),
            })
        return out

    # ---------- 同花顺 ----------

    @retry(max_tries=2)
    def get_ths_limit_up(self, date: str) -> list[dict]:
        """同花顺涨停揭秘（涨停原因 + 封板成功率 + 板型）。date=YYYYMMDD。"""
        data = self._ths_get(
            _THS_LIMIT_UP_URL,
            {"page": 1, "limit": 200, "field": _THS_LIMIT_UP_FIELD,
             "filter": "HS,GEM2STAR", "order_field": "330324",
             "order_type": "0", "date": date},
        )
        info = (data.get("data") or {}).get("info") or []
        out = []
        for it in info:
            out.append({
                "symbol": str(it.get("code", "")).zfill(6),
                "name": str(it.get("name", "")).strip(),
                "price": _f(it.get("latest")),
                "pct": _f(it.get("change_rate")),
                "reason": str(it.get("reason_type", "")).strip(),
                "board_type": str(it.get("limit_up_type", "")).strip(),
                "seal_rate": _f(it.get("limit_up_suc_rate")),
                "break_times": _i(it.get("open_num")) or 0,
                "seal_amount": _f(it.get("order_amount")),
                "high_days": str(it.get("high_days", "")).strip(),
                "first_time": _fmt_unix_time(it.get("first_limit_up_time")),
                "is_again": _i(it.get("is_again_limit")),
            })
        return out

    @retry(max_tries=2)
    def get_ths_hot(self, date: str | None = None) -> list[dict]:
        """同花顺当日强势股（题材归因）。date=YYYY-MM-DD，None 用今天。"""
        if date is None:
            date = dt.date.today().strftime("%Y-%m-%d")
        url = (
            f"http://zx.10jqka.com.cn/event/api/getharden/date/{date}/"
            f"orderby/date/orderway/desc/charset/GBK/"
        )
        data = self._ths_get(url)
        if data.get("errocode", 0) != 0:
            raise RuntimeError(f"同花顺热点错误: {data.get('errormsg', '')}")
        rows = data.get("data") or []
        out = []
        for it in rows:
            out.append({
                "name": str(it.get("name", "")).strip(),
                "symbol": str(it.get("code", "")).zfill(6),
                "reason": str(it.get("reason", "")).strip(),
                "close": _f(it.get("close")),
                "change": _f(it.get("zhangdie")),
                "pct": _f(it.get("zhangfu")),
                "turnover": _f(it.get("huanshou")),
                "amount": _f(it.get("chengjiaoe")),
                "dde_net": _f(it.get("ddejingliang")),
                "market": str(it.get("market", "")).strip(),
            })
        return out
