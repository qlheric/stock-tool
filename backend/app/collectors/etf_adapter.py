"""ETF / 指数基金数据适配器。

数据源（已验证可用）：
- 场内 ETF:  ak.fund_etf_spot_em()        东财实时（1576 只：最新价/IOPV/折溢价/换手/市值）
- 场外指数:  ak.fund_info_index_em()      东财指数型基金（1774 只：净值/各期收益/费率/跟踪标的）
"""
import datetime as dt

import akshare as ak

from app.collectors.base import BaseAdapter, retry
from app.core.logging import get_logger

logger = get_logger("etf_adapter", "data")


def _f(value) -> float | None:
    try:
        if value is None or str(value).strip() in ("", "-", "--", "nan"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


class EtfAdapter(BaseAdapter):
    name = "etf"

    def __init__(self, rate_limit_interval: float = 0.8):
        super().__init__(rate_limit_interval=rate_limit_interval)

    @retry(max_tries=3)
    def get_etf_spot(self) -> list[dict]:
        """场内 ETF 实时行情（东财）。"""
        self._throttle()
        df = ak.fund_etf_spot_em()
        if df is None or df.empty:
            return []
        today = dt.date.today().strftime("%Y-%m-%d")
        records = []
        for _, row in df.iterrows():
            records.append(
                {
                    "symbol": str(row.get("代码", "")).zfill(6),
                    "name": str(row.get("名称", "")).strip(),
                    "snapshot_date": today,
                    "price": _f(row.get("最新价")),
                    "iopv": _f(row.get("IOPV实时估值")),
                    "premium_rate": _f(row.get("溢价率")),
                    "pct_chg": _f(row.get("涨跌幅")),
                    "amount": _f(row.get("成交额")),
                    "volume": _f(row.get("成交量")),
                    "turnover_rate": _f(row.get("换手率")),
                    "total_mv": _f(row.get("总市值")),
                }
            )
        return records

    @retry(max_tries=3)
    def get_etf_hist_momentum(self, symbol: str) -> dict:
        """单只场内 ETF 历史动量（新浪，近1月/3月/6月/1年收益 %）。

        symbol: 6 位代码（自动加 sh/sz 前缀）。
        用日涨跌幅累乘计算（不受份额折算/除权影响）。
        """
        self._throttle()
        sina_symbol = f"sh{symbol}" if symbol.startswith("5") else f"sz{symbol}"
        df = ak.fund_etf_hist_sina(symbol=sina_symbol)
        if df is None or df.empty or len(df) < 2:
            return {}
        close = df["close"].astype(float)
        # 日收益率序列（过滤异常单日：|涨跌|>30% 视为数据断层/除权残留，避免动量失真）
        daily_ret = close.pct_change().dropna()
        daily_ret = daily_ret[(daily_ret > -0.30) & (daily_ret < 0.30)]
        if daily_ret.empty:
            return {}
        rets = daily_ret.tolist()

        def cum_ret(n: int) -> float | None:
            """最近 n 个有效交易日累计收益（异常日已过滤）。"""
            window = rets[-n:]
            if len(window) < max(10, n // 2):  # 数据不足则不计算
                return None
            prod = 1.0
            for r in window:
                prod *= (1 + r)
            return round((prod - 1) * 100, 2)

        return {
            "ret_1m": cum_ret(21),
            "ret_3m": cum_ret(63),
            "ret_6m": cum_ret(126),
            "ret_1y": cum_ret(250),
        }

    @retry(max_tries=3)
    def get_fund_index(self) -> list[dict]:
        """场外指数基金（东财全量排行，20127 只 → 过滤指数型）。

        改用 fund_open_fund_rank_em（含各期收益/费率），
        只保留指数/联接类（简称含"指数""联接"或"ETF"），
        覆盖 AI/半导体等全部行业联接基金（旧数据源 fund_info_index_em 仅 1774 只，严重不全）。
        """
        self._throttle()
        df = ak.fund_open_fund_rank_em(symbol="全部")
        if df is None or df.empty:
            return []

        records = []
        for _, row in df.iterrows():
            name = str(row.get("基金简称", "")).strip()
            # 过滤：仅指数型/联接型（排除主动权益/债券/货币等）
            if not any(k in name for k in ("指数", "联接", "ETF")):
                continue
            records.append(
                {
                    "symbol": str(row.get("基金代码", "")).zfill(6),
                    "name": name,
                    "nav": _f(row.get("单位净值")),
                    "nav_date": str(row.get("净值日期", ""))[:10],
                    "pct_chg": _f(row.get("日增长率")),
                    "ret_1w": _f(row.get("近1周")),
                    "ret_1m": _f(row.get("近1月")),
                    "ret_3m": _f(row.get("近3月")),
                    "ret_6m": _f(row.get("近6月")),
                    "ret_1y": _f(row.get("近1年")),
                    "ret_2y": _f(row.get("近2年")),
                    "ret_3y": _f(row.get("近3年")),
                    "fee_rate": _f(str(row.get("手续费", "")).replace("%", "")),
                    "min_purchase": "",
                    "track_index": "",
                    "track_type": "",
                }
            )
        logger.info("场外指数基金（全量过滤）: %d 只", len(records))
        return records
