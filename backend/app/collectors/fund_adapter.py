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
import time

import akshare as ak

from app.collectors.base import BaseAdapter, retry
from app.core.logging import get_logger
from app.utils.stock_code import symbol_to_ts_code

logger = get_logger("fund_adapter", "data")

# 同花顺大单追踪（ddzz）每页固定 50 行：akshare `stock_fund_flow_big_deal` 用它顺序抓
# `page_num` 页再 `pd.concat(ignore_index=True)`（100 页 x 50 = 5000）。
# 「页恰 50 行」经库内实证（2026-10-03，30 个交易日）：①每天恰好 5000 行 = 100 x 50；
# ②按 50 行切块时**块内成交时间 100% 严格降序**，按 100 / 500 行切块则降到 64% / 20%
# ⇒ 50 即真实页长（错页长会把页边界切歪）。见 `_dedupe_big_deals` 头注。
_BIG_DEAL_PAGE_SIZE = 50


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
        # 2026-10-03：跨页去重（只去「页间重逢」这一可确证的部分；页内重复原样保留）
        records, stats = _dedupe_big_deals(records)
        logger.info(
            "大单成交取数：帧 %d 行 / %d 页，跨页去重 -%d 行，页内重复保留 %d 行（待裁语义）",
            stats["rows_in"], stats["pages"], stats["dup_crosspage"], stats["dup_intra"],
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
    def get_margin_detail(self, trade_date: str) -> tuple[list[dict], dict]:
        """沪深北三所融资融券个股明细（交易所官方源）。

        A3（2026-10-03）：返回 `(records, status)`。`status` 形如
        `{"sse": True, "szse": True, "bse": False}`，**逐所**标记是否取数成功。

        原实现三所各自 try/except 只 `logger.warning` 就把残缺结果拼进同一个 `records`
        返回 ⇒ 调用方无从分辨「完整一天」与「三所里挂了一所」，且失败所当日的真实缺口
        永不回补（DB 实证 2026-08-26：SH **0** / SZ 1848 / BJ 253，对照 08-25、08-27
        SH 均为 1674 / BJ 578）。**是否落库由调用方据 status 决定**（本适配器只负责报告）。

        :return: `(records, status)`；某所抛异常 ⇒ 该所 status 为 False，其**已拼进
            records 的部分行也一并作废**（调用方按 status 整日丢弃，不做"缺哪所补哪所"）。
        """
        records: list[dict] = []
        status = {"sse": False, "szse": False, "bse": False}
        d = trade_date.replace("-", "")

        def _collect(df, symbol_key: str) -> int:
            """把一个交易所的 DataFrame 解析进 records，**返回本次新增的行数**。

            🔴 2026-10-10 DSH 加返回行数（原实现无返回值）：原判据是"不抛异常即视为成功"，
            实测出现过**交易所腿返回 0 行却被判成功** ✗ —— 10-09 状态三所全 True、实际只写了
            Tushare 补的 2001 行（10-08 对照为 4109 行）⇒ **残缺数据冒充完整**，正是本适配器
            docstring 立的那条红线要防的事。⇒ 现在**一律按"实际拿到几行"判该所成败**。
            """
            n = 0
            for _, row in df.iterrows():
                symbol = str(row.get(symbol_key, "")).zfill(6)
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
                n += 1
            return n

        # 上交所（列名「标的证券代码」）
        try:
            n = _collect(ak.stock_margin_detail_sse(date=d), "标的证券代码")
            if n:
                status["sse"] = True
            else:
                logger.error("上交所融资融券**返空**（0 行）⇒ 该所判失败（防残缺冒充完整）")
        except Exception as exc:  # noqa: BLE001
            logger.error("上交所融资融券获取失败: %s", exc)

        # 深交所（列名「证券代码」）
        try:
            n = _collect(ak.stock_margin_detail_szse(date=d), "证券代码")
            if n:
                status["szse"] = True
            else:
                logger.error("深交所融资融券**返空**（0 行）⇒ 该所判失败（防残缺冒充完整）")
        except Exception as exc:  # noqa: BLE001
            logger.error("深交所融资融券获取失败: %s", exc)

        # 北交所（列名「证券代码」）
        try:
            n = _collect(ak.stock_margin_bse(date=d), "证券代码")
            if n:
                status["bse"] = True
            else:
                logger.error("北交所融资融券**返空**（0 行）⇒ 该所判失败（防残缺冒充完整）")
        except Exception as exc:  # noqa: BLE001
            logger.error("北交所融资融券获取失败: %s", exc)

        # 🔴 2026-10-10 DSH：**BSE 不参与"完整性"硬门槛**（口径按实测定，不按直觉）。
        #   证据：后缀修正后 10-08 落库 4,109 行 = `.SH 2001 + .SZ 2108`，**`.BJ` 真行为 0** ✓；
        #   而 `ak.stock_margin_bse()` 返回的行是**非北交所的码**（如 510050/159100，被错标成 .BJ）
        #   ⇒ 该腿**结构性拿不到真正的北交所两融行**。若把 bse 当硬门槛 ⇒ `margin_detail`
        #   **永远无法落库** ✗（红线被自己卡死）。⇒ 定：**sse + szse 硬门槛，bse 可空**
        #   （有行照收；无行只记一行 WARNING、不判失败）。
        bad = [k for k, v in status.items() if not v and k != "bse"]
        if not status.get("bse", False):
            logger.warning("北交所腿本次 0 行（该腿结构性拿不到真北交所行）⇒ 不计入完整性门槛（sse+szse 为准）")

        # 🔴 2026-10-09 DSH 加：**备用源兜底**（Tushare `margin_detail`）。
        #   事故背景：2026-10-08 与 10-09 **连续两日** sse 腿失败 ⇒ 按"三所缺一不落库"
        #   整日丢弃 ⇒ 缺口**永不回补**（10-08 至今 0 行，DB 实证）。交易所腿仍是主源，
        #   这里**只在缺腿时**兜底、**绝不覆盖**已成功的所。
        #   红线不变：兜底后若仍不全 ⇒ status 保持 False ⇒ 调用方照旧整日丢弃（不落残缺）。
        if bad:
            filled = self._fill_margin_from_tushare(trade_date, set(bad))
            # ⚠️ 判据必须是**真的补到行**：空 dict 也 truthy ⇒ 曾误打"该日现在完整"（2026-10-09 实测）
            if filled.get("rows"):
                for it in filled["rows"]:
                    records.append(it)
                for ex in filled["exchanges"]:
                    status[ex] = True
                logger.info(
                    "融资融券明细备用源兜底（%s）：交易所缺 %s ⇒ Tushare 补齐 %s（%d 条，该日现在完整）",
                    trade_date, ",".join(sorted(bad)), ",".join(sorted(filled["exchanges"])), len(filled["rows"]),
                )
            else:
                logger.warning("融资融券明细备用源兜底未生效（%s）：缺 %s 仍未补齐", trade_date, ",".join(sorted(bad)))
            # ⚠️ 重算时必须**沿用同一条 bse-可空口径**，否则上面刚排除的 bse 又被算回来 ✗
            bad = [k for k, v in status.items() if not v and k != "bse"]

        if bad:
            logger.error("融资融券明细获取不全（%s）：失败所 %s，共 %d 条（调用方将据 status 决定是否落库）",
                         trade_date, ",".join(bad), len(records))
        else:
            logger.info("融资融券明细获取完成（%s）：%d 条", trade_date, len(records))
        return records, status

    # 交易所后缀 ↔ 所名（Tushare 返回的是**全码**，如 `000001.SZ`）
    _EX_BY_SUFFIX = {".SH": "sse", ".SZ": "szse", ".BJ": "bse"}

    def _fill_margin_from_tushare(self, trade_date: str, missing: set[str]) -> dict:
        """交易所缺腿时，用 Tushare `margin_detail` 补齐**缺的那几个所**。

        字段映射（与交易所腿同口径，对照库表 `margin_detail` 四列）：
          `margin_balance ← rzye` ｜ `margin_buy ← rzmre`
          `short_balance  ← rqye` ｜ `short_volume ← rqyl`

        实测要点（2026-10-09 亲测）：
        - Tushare `margin_detail(trade_date=YYYYMMDD)` 返回全市场（10-08 实测 **4,454 行**）；
        - 偶发 `Response ended prematurely` 是**瞬时**故障、重试即通 ⇒ 这里**自带重试**；
        - 只补 `missing` 里的所，已成功的所**一行都不动**（不用备用源覆盖主源）。

        :return: `{"rows": [...], "exchanges": set()}`；不可用/取不到 ⇒ 两个键都为空。
        """
        empty = {"rows": [], "exchanges": set()}
        try:
            from app.collectors.tushare_adapter import get_adapter
            ad = get_adapter()
            if ad is None:
                logger.warning("融资融券兜底跳过：Tushare 未配置 token")
                return empty
            pro = ad._api()
        except Exception as exc:  # noqa: BLE001
            logger.warning("融资融券兜底跳过：Tushare 适配器不可用（%s）", exc)
            return empty

        df = None
        d = trade_date.replace("-", "")
        for attempt in (1, 2, 3):
            try:
                df = pro.margin_detail(trade_date=d)
                break
            except Exception as exc:  # noqa: BLE001
                if attempt == 3:
                    logger.warning("融资融券兜底失败：Tushare margin_detail 三次都不通（%s）", exc)
                    return empty
                time.sleep(2 * attempt)
        if df is None or getattr(df, "empty", True):
            logger.warning("融资融券兜底跳过：Tushare margin_detail(%s) 返空", d)
            return empty

        rows: list[dict] = []
        got: set[str] = set()
        for _, r in df.iterrows():
            code = str(r.get("ts_code", "")).strip().upper()
            ex = self._EX_BY_SUFFIX.get(code[-3:])
            if ex is None or ex not in missing:
                continue                      # 只要缺的那几个所
            rows.append(
                {
                    "ts_code": code,
                    "trade_date": trade_date,
                    "margin_balance": _f(r.get("rzye")),
                    "margin_buy": _f(r.get("rzmre")),
                    "short_balance": _f(r.get("rqye")),
                    "short_volume": _f(r.get("rqyl")),
                }
            )
            got.add(ex)
        if not rows:
            return empty
        return {"rows": rows, "exchanges": got}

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
            if d.replace("-", "") < start_date.replace("-", ""):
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


def _dedupe_big_deals(
    records: list[dict], page_size: int = _BIG_DEAL_PAGE_SIZE
) -> tuple[list[dict], dict]:
    """大单跨页去重：只去掉「可确证」的页间重逢，页内重复**原样保留**。

    病因（DSH 2026-10-03 审计）：akshare 对大单追踪**顺序抓 100 页再 concat**，而每页都是
    同花顺「当刻滚动窗口」的独立快照 ⇒ 同一笔大单会被两次分页请求重复送达。
    库内实证（30 个交易日 / 150000 行）：全列逐字重复 18189 行，其中 88.2% 落在**不同的
    50 行页**（必是两次请求送来同一笔）、11.8% 落在**同一页内**。

    两条线刻意区别对待（同族 `pledge_detail` 窄键调查的教训：看起来对的去重会删真数据）：
    - 跨页重逢 ⇒ 分页重叠，可确证 ⇒ 去重（保留首次出现的那行）；
    - 页内重复 ⇒ 同一页同列同值，**可能是真多笔**（同秒同价同量的两笔成交），
      属业务语义**待裁** ⇒ 原样落库，只计数（`dup_intra`）。

    页边界由「行序 == 分页顺序」重建：`df` 来自 `pd.concat(ignore_index=True)`，行序不丢，
    按 `page_size` 切块即还原每次请求返回的那一页。
    **帧长不是页长整数倍**（上游改页长 / 尾页残缺）⇒ 页边界无法确证，**不去重**并告警：
    切歪了会把真多笔当重叠删掉 —— 宁可留着重复，不可删真数据。

    :return: `(去重后记录, 计数)`；计数键：rows_in / pages / dup_crosspage / dup_intra / deduped。
    """
    n = len(records)
    stats = {
        "rows_in": n,
        "pages": n // page_size,
        "dup_crosspage": 0,
        "dup_intra": 0,
        "deduped": False,
    }
    if n == 0:
        return records, stats
    if n % page_size != 0:
        logger.warning(
            "大单成交帧长 %d 非页长(%d)整数倍：页边界无法确证，本次不去重（保留全部 %d 行）",
            n, page_size, n,
        )
        return records, stats

    stats["deduped"] = True
    first_page: dict[tuple, int] = {}
    out: list[dict] = []
    for i, rec in enumerate(records):
        page = i // page_size
        key = (
            rec["trade_time"], rec["symbol"], rec["name"],
            rec["price"], rec["vol"], rec["amount"], rec["deal_type"],
        )
        seen = first_page.get(key)
        if seen is None:
            first_page[key] = page
            out.append(rec)
        elif seen == page:
            stats["dup_intra"] += 1
            out.append(rec)  # 页内重复：保留（待裁）
        else:
            stats["dup_crosspage"] += 1  # 跨页重逢：丢弃
    return out, stats


def _f(value) -> float | None:
    """安全转 float。"""
    try:
        if value is None or str(value).strip() in ("", "-", "--"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None
