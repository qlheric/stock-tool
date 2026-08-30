"""资金 / 衍生品 / 国际市场数据适配器（AkShare）。

已验证的可用接口（东财个股主力资金与新浪席位持仓在本环境不可用，见注释）：
- stock_fund_flow_big_deal()              大单成交明细（东财）✅
- stock_fund_flow_industry()              行业资金流（东财）✅
- stock_hsgt_fund_flow_summary_em()       北向资金汇总（东财）✅
- stock_hsgt_individual_em(symbol)        北向个股持股（东财）✅
- stock_margin_detail_sse/szse/bse(date)  融资融券明细（交易所官方）✅
- futures_main_sina(symbol, ...)          股指期货主连（新浪）✅
- index_us_stock_sina(symbol)             美股指数（新浪）✅
- index_global_name_table / hist_sina     全球指数（新浪）✅
- fx_spot_quote()                         外汇实时（新浪）✅
"""
import datetime as dt

import akshare as ak

from app.collectors.base import BaseAdapter, retry
from app.core.logging import get_logger
from app.utils.stock_code import symbol_to_ts_code

logger = get_logger("fund_adapter", "data")


class FundAdapter(BaseAdapter):
    name = "fund"

    def __init__(self, rate_limit_interval: float = 0.8):
        super().__init__(rate_limit_interval=rate_limit_interval)

    # ---------- 大单成交 ----------

    @retry(max_tries=3)
    def get_big_deals(self) -> list[dict]:
        """最新大单成交明细（东财，约 5000 条滚动）。"""
        self._throttle()
        df = ak.stock_fund_flow_big_deal()
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            # 注意：东财列名为「大单性质」（含买卖方向），成交额单位为「万元」
            records.append(
                {
                    "trade_time": str(row.get("成交时间", ""))[:19],
                    "symbol": str(row.get("股票代码", "")).zfill(6),
                    "name": str(row.get("股票简称", "")).strip(),
                    "price": _f(row.get("成交价格")),
                    "vol": _f(row.get("成交量")),
                    # 万元 -> 元
                    "amount": (_f(row.get("成交额")) or 0) * 1e4,
                    "deal_type": str(row.get("大单性质", "")).strip(),
                }
            )
        return records

    # ---------- 行业资金流 ----------

    @retry(max_tries=3)
    def get_industry_flows(self) -> list[dict]:
        """行业资金流排行（东财，最新交易日）。

        列（位置索引，避免中文列名编码问题）：
        0=排名 1=行业 2=行业指数 3=涨跌幅 4=主力净流入(亿) 5=主力净占比 8=领涨股 9=领涨股涨跌幅
        """
        self._throttle()
        df = ak.stock_fund_flow_industry()
        if df is None or df.empty:
            return []
        trade_date = dt.date.today().strftime("%Y-%m-%d")
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append(
                {
                    "industry": str(v[1]).strip() if len(v) > 1 else "",
                    "trade_date": trade_date,
                    "main_net_inflow": _f(v[4]) if len(v) > 4 else None,  # 亿
                    "pct_chg": _f(v[3]) if len(v) > 3 else None,
                    "leader_name": str(v[8]).strip() if len(v) > 8 else "",
                    "leader_pct": _f(v[9]) if len(v) > 9 else None,
                }
            )
        return records

    # ---------- 北向汇总 ----------

    @retry(max_tries=3)
    def get_north_summary(self) -> list[dict]:
        """北向资金汇总（东财）。

        注：2024-08 起交易所停止披露北向实时净买入，净流入字段为 0；
        保留"成交净买额"（亿）与涨跌家数作为市场情绪参考。
        """
        self._throttle()
        df = ak.stock_hsgt_fund_flow_summary_em()
        if df is None or df.empty:
            return []
        trade_date = dt.date.today().strftime("%Y-%m-%d")
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            typ = str(v[1]).strip() if len(v) > 1 else ""
            board = str(v[2]).strip() if len(v) > 2 else ""
            records.append(
                {
                    "item": f"{typ}-{board}" if board and board != typ else typ,
                    "trade_date": trade_date,
                    "net_inflow": _f(v[5]) if len(v) > 5 else None,  # 成交净买额（亿）
                    "buy_amount": _f(v[8]) if len(v) > 8 else None,  # 上涨家数
                    "sell_amount": _f(v[10]) if len(v) > 10 else None,  # 下跌家数
                }
            )
        return records

    # ---------- 北向个股持股 ----------

    @retry(max_tries=3)
    def get_north_hold(self, symbol: str) -> list[dict]:
        """北向个股持股（东财）。symbol 为 6 位代码。

        注：数据截止 2024-08（交易所停止披露），作为历史参考。
        """
        self._throttle()
        df = ak.stock_hsgt_individual_em(symbol=symbol)
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            records.append(
                {
                    "ts_code": symbol_to_ts_code(symbol),
                    "trade_date": str(row.get("持股日期", ""))[:10],
                    "hold_share": _f(row.get("持股数量")),
                    "hold_mv": _f(row.get("持股市值")),
                    "hold_ratio": _f(row.get("持股占流通股百分比")),
                    "pct_chg": _f(row.get("当日涨跌幅")),
                }
            )
        return records

    # ---------- 融资融券 ----------

    @retry(max_tries=3)
    def get_margin_detail(self, trade_date: str) -> list[dict]:
        """沪深北三所融资融券个股明细（交易所官方源）。"""
        records = []
        d = trade_date.replace("-", "")

        # 上交所
        try:
            df = ak.stock_margin_detail_sse(date=d)
            for _, row in df.iterrows():
                symbol = str(row.get("标的证券代码", "")).zfill(6)
                if not symbol or symbol == "000000":
                    continue
                records.append(
                    {
                        "ts_code": symbol_to_ts_code(symbol),
                        "trade_date": trade_date,
                        "margin_balance": _f(row.get("融资余额")),
                        "margin_buy": _f(row.get("融资买入额")),
                        "short_balance": _f(row.get("融券余额")),
                        "short_volume": _f(row.get("融券余量")),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("上交所融资融券获取失败: %s", exc)

        # 深交所
        try:
            df = ak.stock_margin_detail_szse(date=d)
            for _, row in df.iterrows():
                symbol = str(row.get("证券代码", "")).zfill(6)
                if not symbol or symbol == "000000":
                    continue
                records.append(
                    {
                        "ts_code": symbol_to_ts_code(symbol),
                        "trade_date": trade_date,
                        "margin_balance": _f(row.get("融资余额")),
                        "margin_buy": _f(row.get("融资买入额")),
                        "short_balance": _f(row.get("融券余额")),
                        "short_volume": _f(row.get("融券余量")),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("深交所融资融券获取失败: %s", exc)

        # 北交所
        try:
            df = ak.stock_margin_bse(date=d)
            for _, row in df.iterrows():
                symbol = str(row.get("证券代码", "")).zfill(6)
                if not symbol or symbol == "000000":
                    continue
                records.append(
                    {
                        "ts_code": symbol_to_ts_code(symbol),
                        "trade_date": trade_date,
                        "margin_balance": _f(row.get("融资余额")),
                        "margin_buy": _f(row.get("融资买入额")),
                        "short_balance": _f(row.get("融券余额")),
                        "short_volume": _f(row.get("融券余量")),
                    }
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("北交所融资融券获取失败: %s", exc)

        logger.info("融资融券明细获取完成（%s）：%d 条", trade_date, len(records))
        return records

    # ---------- 股指期货主连 ----------

    @retry(max_tries=3)
    def get_futures_main(
        self, fut_code: str, start_date: str, end_date: str | None = None
    ) -> list[dict]:
        """股指期货主连日线（新浪）。fut_code: IF0/IC0/IH0/IM0。"""
        self._throttle()
        if end_date is None:
            end_date = dt.date.today().strftime("%Y%m%d")
        df = ak.futures_main_sina(
            symbol=fut_code,
            start_date=start_date.replace("-", ""),
            end_date=end_date.replace("-", ""),
        )
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            records.append(
                {
                    "fut_code": fut_code,
                    "trade_date": str(row.get("日期", ""))[:10],
                    "open": _f(row.get("开盘价")),
                    "high": _f(row.get("最高价")),
                    "low": _f(row.get("最低价")),
                    "close": _f(row.get("收盘价")),
                    "settle": _f(row.get("动态结算价")),
                    "volume": _f(row.get("成交量")),
                    "open_interest": _f(row.get("持仓量")),
                }
            )
        return records

    # ---------- 国际市场 ----------

    @retry(max_tries=3)
    def get_us_index(self, symbol: str, item_code: str, item_name: str,
                     start_date: str, end_date: str | None = None) -> list[dict]:
        """美股指数日线（新浪）。symbol 如 .INX/.IXIC/.DJI。"""
        self._throttle()
        if end_date is None:
            end_date = dt.date.today().strftime("%Y%m%d")
        df = ak.index_us_stock_sina(symbol=symbol)
        if df is None or df.empty:
            return []
        s, e = start_date.replace("-", ""), end_date.replace("-", "")
        records = []
        prev_close = None
        for _, row in df.iterrows():
            d = str(row.get("date", ""))[:10]
            dnum = d.replace("-", "")
            if not (s <= dnum <= e):
                prev_close = _f(row.get("close"))
                continue
            close = _f(row.get("close"))
            pct = round((close / prev_close - 1) * 100, 4) if prev_close else None
            records.append(
                {
                    "item_code": item_code,
                    "item_name": item_name,
                    "trade_date": d,
                    "close": close,
                    "pct_chg": pct,
                }
            )
            prev_close = close
        return records

    @retry(max_tries=3)
    def get_global_index(
        self, symbol: str, item_code: str, item_name: str, start_date: str
    ) -> list[dict]:
        """全球指数日线（新浪）。symbol 用名称表代码（如恒生指数）。"""
        self._throttle()
        df = ak.index_global_hist_sina(symbol=symbol)
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            d = str(row.get("date", ""))[:10]
            if d < start_date.replace("-", ""):
                continue
            close = _f(row.get("close"))
            pre_close = _f(row.get("pre_close"))
            pct = round((close / pre_close - 1) * 100, 4) if pre_close else None
            records.append(
                {
                    "item_code": item_code,
                    "item_name": item_name,
                    "trade_date": d,
                    "close": close,
                    "pct_chg": pct,
                }
            )
        return records

    @retry(max_tries=3)
    def get_hk_index(
        self, symbol: str, item_code: str, item_name: str, start_date: str
    ) -> list[dict]:
        """港股指数日线（新浪）。symbol 如 HSI/HSTECH。"""
        self._throttle()
        df = ak.stock_hk_index_daily_sina(symbol=symbol)
        if df is None or df.empty:
            return []
        s = start_date.replace("-", "")
        records = []
        prev_close = None
        for _, row in df.iterrows():
            d = str(row.get("date", ""))[:10]
            dnum = d.replace("-", "")
            if dnum < s:
                prev_close = _f(row.get("close"))
                continue
            close = _f(row.get("close"))
            pct = round((close / prev_close - 1) * 100, 4) if prev_close else None
            records.append(
                {
                    "item_code": item_code,
                    "item_name": item_name,
                    "trade_date": d,
                    "close": close,
                    "pct_chg": pct,
                }
            )
            prev_close = close
        return records

    @retry(max_tries=3)
    def get_fx_spot(self) -> list[dict]:
        """外汇实时报价（新浪），转为市场日度。列：货币对/买入价/卖出价。

        用位置索引取值（避免中文列名编码不一致问题）。
        """
        self._throttle()
        df = ak.fx_spot_quote()
        if df is None or df.empty:
            return []
        today = dt.date.today().strftime("%Y-%m-%d")
        cols = list(df.columns)
        # 按位置取：0=货币对, 1=买入价, 2=卖出价
        records = []
        for _, row in df.iterrows():
            values = [row[c] for c in cols]
            name = str(values[0]).strip() if len(values) > 0 else ""
            bid = _f(values[1]) if len(values) > 1 else None
            ask = _f(values[2]) if len(values) > 2 else None
            latest = bid if bid is not None else ask
            records.append(
                {
                    "item_code": name,
                    "item_name": name,
                    "trade_date": today,
                    "close": latest,
                    "pct_chg": None,  # 由 update_market 用历史价补算
                }
            )
        return records


def _f(value) -> float | None:
    """安全转 float。"""
    try:
        if value is None or str(value).strip() in ("", "-", "--"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None
