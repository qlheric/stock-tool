"""P1 市场结构数据适配器（AkShare，全部实测可用）。

- stock_lhb_detail_em()          龙虎榜个股详情（含上榜原因/净买额/上榜后N日）✅
- stock_lhb_jgmmtj_em()          龙虎榜机构买卖每日统计 ✅
- stock_lhb_hyyyb_em()           龙虎榜活跃营业部（游资席位）✅
- stock_hsgt_hist_em("北向资金")  北向资金历史日度（2014 至今）✅
- stock_board_concept_name_ths() 同花顺概念名单（375 个）✅
- stock_board_concept_index_ths() 同花顺概念指数日线（逐概念）✅
- stock_board_concept_summary_ths() 同花顺概念概览（驱动事件/龙头股）✅

注意（README 关键点 3）：东财/同花顺返回中文列名，row.get("中文列名") 因字节
不匹配会返回 None —— 一律用位置索引 v = [row[c] for c in df.columns] 取值。
"""
import datetime as dt

import akshare as ak

from app.collectors.base import BaseAdapter, retry
from app.core.logging import get_logger

logger = get_logger("market_struct_adapter", "data")


def _f(value) -> float | None:
    try:
        if value is None or str(value).strip() in ("", "-", "--", "nan", "NaN"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value) -> int | None:
    v = _f(value)
    return int(v) if v is not None else None


class MarketStructAdapter(BaseAdapter):
    name = "market_struct"

    def __init__(self, rate_limit_interval: float = 0.3):
        super().__init__(rate_limit_interval=rate_limit_interval)

    # ---------- 龙虎榜 ----------

    @retry(max_tries=3)
    def get_lhb_details(self, start_date: str, end_date: str) -> list[dict]:
        """龙虎榜个股详情。start/end 格式 YYYYMMDD。"""
        self._throttle()
        df = ak.stock_lhb_detail_em(start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "symbol": str(v[1]).zfill(6) if len(v) > 1 else "",
                "name": str(v[2]).strip() if len(v) > 2 else "",
                "trade_date": str(v[3]).strip() if len(v) > 3 else "",
                "interpret": str(v[4]).strip() if len(v) > 4 else "",
                "close": _f(v[5]) if len(v) > 5 else None,
                "pct_chg": _f(v[6]) if len(v) > 6 else None,
                "lhb_net": _f(v[7]) if len(v) > 7 else None,
                "lhb_buy": _f(v[8]) if len(v) > 8 else None,
                "lhb_sell": _f(v[9]) if len(v) > 9 else None,
                "lhb_amount": _f(v[10]) if len(v) > 10 else None,
                "market_amount": _f(v[11]) if len(v) > 11 else None,
                "net_ratio": _f(v[12]) if len(v) > 12 else None,
                "amount_ratio": _f(v[13]) if len(v) > 13 else None,
                "turnover_rate": _f(v[14]) if len(v) > 14 else None,
                "float_mv": _f(v[15]) if len(v) > 15 else None,
                "reason": str(v[16]).strip() if len(v) > 16 else "",
                "ret_1d": _f(v[17]) if len(v) > 17 else None,
                "ret_2d": _f(v[18]) if len(v) > 18 else None,
                "ret_5d": _f(v[19]) if len(v) > 19 else None,
                "ret_10d": _f(v[20]) if len(v) > 20 else None,
            })
        return records

    @retry(max_tries=3)
    def get_lhb_institutions(self, start_date: str, end_date: str) -> list[dict]:
        """龙虎榜机构买卖每日统计（机构净买榜）。"""
        self._throttle()
        df = ak.stock_lhb_jgmmtj_em(start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "symbol": str(v[1]).zfill(6) if len(v) > 1 else "",
                "name": str(v[2]).strip() if len(v) > 2 else "",
                "trade_date": str(v[15]).strip() if len(v) > 15 else "",  # 上榜日期
                "close": _f(v[3]) if len(v) > 3 else None,
                "pct_chg": _f(v[4]) if len(v) > 4 else None,
                "jg_buy_count": _i(v[5]) if len(v) > 5 else None,
                "jg_sell_count": _i(v[6]) if len(v) > 6 else None,
                "jg_net": _f(v[9]) if len(v) > 9 else None,  # 机构买入净额（元）
                "reason": str(v[14]).strip() if len(v) > 14 else "",
            })
        return records

    @retry(max_tries=3)
    def get_lhb_seats(self, start_date: str, end_date: str) -> list[dict]:
        """龙虎榜活跃营业部（游资席位）。"""
        self._throttle()
        df = ak.stock_lhb_hyyyb_em(start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "seat_name": str(v[1]).strip() if len(v) > 1 else "",
                "trade_date": str(v[2]).strip() if len(v) > 2 else "",
                "buy_count": _i(v[3]) if len(v) > 3 else None,
                "sell_count": _i(v[4]) if len(v) > 4 else None,
                "buy_amount": _f(v[5]) if len(v) > 5 else None,
                "sell_amount": _f(v[6]) if len(v) > 6 else None,
                "net_amount": _f(v[7]) if len(v) > 7 else None,
                "stocks": str(v[8]).strip() if len(v) > 8 else "",
                "seat_code": str(v[9]).strip() if len(v) > 9 else "",
            })
        return records

    # ---------- 北向 ----------

    @retry(max_tries=3)
    def get_north_history(self) -> list[dict]:
        """北向资金历史日度（亿）。"""
        self._throttle()
        df = ak.stock_hsgt_hist_em(symbol="北向资金")
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "trade_date": str(v[0]).strip() if len(v) > 0 else "",
                "net_buy": _f(v[1]) if len(v) > 1 else None,
                "buy_amount": _f(v[2]) if len(v) > 2 else None,
                "sell_amount": _f(v[3]) if len(v) > 3 else None,
                "cum_net": _f(v[4]) if len(v) > 4 else None,
                "hold_mv": _f(v[7]) if len(v) > 7 else None,
                "leader_name": str(v[8]).strip() if len(v) > 8 else "",
                "leader_pct": _f(v[9]) if len(v) > 9 else None,
                "idx_name": str(v[10]).strip() if len(v) > 10 else "沪深300",
                "idx_pct": _f(v[11]) if len(v) > 11 else None,
            })
        return records

    # ---------- 同花顺概念 ----------

    @retry(max_tries=3)
    def get_concept_list(self) -> list[dict]:
        """同花顺概念名单（375 个，name/code）。"""
        self._throttle()
        df = ak.stock_board_concept_name_ths()
        if df is None or df.empty:
            return []
        return [
            {"name": str(row["name"]).strip(), "code": str(row["code"]).strip()}
            for _, row in df.iterrows()
        ]

    @retry(max_tries=2)
    def get_concept_index(self, concept_name: str, start_date: str = "20240101") -> list[dict]:
        """单个概念指数日线（仅取收盘/量额，start_date YYYYMMDD）。"""
        self._throttle()
        df = ak.stock_board_concept_index_ths(
            symbol=concept_name, start_date=start_date,
            end_date=dt.date.today().strftime("%Y%m%d"),
        )
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "trade_date": str(v[0]).strip() if len(v) > 0 else "",
                "open": _f(v[1]) if len(v) > 1 else None,
                "high": _f(v[2]) if len(v) > 2 else None,
                "low": _f(v[3]) if len(v) > 3 else None,
                "close": _f(v[4]) if len(v) > 4 else None,
                "volume": _f(v[5]) if len(v) > 5 else None,
                "amount": _f(v[6]) if len(v) > 6 else None,
            })
        return records

    @retry(max_tries=3)
    def get_concept_events(self) -> list[dict]:
        """同花顺概念概览（驱动事件/龙头股，约 50 条）。"""
        self._throttle()
        df = ak.stock_board_concept_summary_ths()
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "event_date": str(v[0]).strip() if len(v) > 0 else "",
                "concept_name": str(v[1]).strip() if len(v) > 1 else "",
                "event": str(v[2]).strip() if len(v) > 2 else "",
                "leader": str(v[3]).strip() if len(v) > 3 else "",
                "member_count": _i(v[4]) if len(v) > 4 else None,
            })
        return records
