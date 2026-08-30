"""增强数据适配器：新闻（含情感分析）/ 财务指标 / 估值序列。

数据源（已验证可用）：
- 新闻:     ak.stock_news_em(symbol)          东财个股新闻（标题/时间/来源/摘要）
- 财务:     ak.stock_financial_analysis_indicator(symbol, start_year)  东财季度财务指标
- 估值:     ak.stock_zh_valuation_baidu(symbol, indicator, period)    百度 PE/PB 序列
"""
import datetime as dt

import akshare as ak

from app.collectors.base import BaseAdapter, retry
from app.collectors.sentiment import analyze as analyze_sentiment
from app.core.logging import get_logger

logger = get_logger("enhance_adapter", "data")


def _to_float(value) -> float | None:
    try:
        if value is None or str(value).strip() in ("", "-", "--", "nan"):
            return None
        return float(str(value).replace("%", "").replace(",", ""))
    except (TypeError, ValueError):
        return None


class EnhanceAdapter(BaseAdapter):
    name = "enhance"

    def __init__(self, rate_limit_interval: float = 0.8):
        super().__init__(rate_limit_interval=rate_limit_interval)

    # ---------- 新闻 ----------

    @retry(max_tries=3)
    def get_news(self, symbol: str, ts_code: str, limit: int = 20) -> list[dict]:
        """个股新闻（含情感分析）。"""
        self._throttle()
        df = ak.stock_news_em(symbol=symbol)
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.head(limit).iterrows():
            title = str(row.get("新闻标题", "")).strip()
            summary = str(row.get("新闻内容", "")).strip()
            score, label = analyze_sentiment(title, summary)
            records.append(
                {
                    "ts_code": ts_code,
                    "title": title[:200],
                    "summary": summary[:1000],
                    "source": str(row.get("文章来源", "")).strip(),
                    "publish_time": str(row.get("发布时间", ""))[:19],
                    "url": str(row.get("新闻链接", "")).strip(),
                    "sentiment_score": score,
                    "sentiment_label": label,
                }
            )
        return records

    # ---------- 财务指标 ----------

    @retry(max_tries=3)
    def get_financial(self, symbol: str, ts_code: str, years: int = 3) -> list[dict]:
        """季度财务指标（东财）。years: 拉取年数（刷新时用 1 年即可覆盖新财报）。"""
        self._throttle()
        df = ak.stock_financial_analysis_indicator(symbol=symbol, start_year=str(dt.date.today().year - years))
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            report_date = str(row.get("日期", ""))[:10]
            if len(report_date) != 10:
                continue
            records.append(
                {
                    "ts_code": ts_code,
                    "report_date": report_date,
                    "eps": _to_float(row.get("摊薄每股收益(元)")),
                    "bps": _to_float(row.get("每股净资产_调整前(元)")),
                    "roe": _to_float(row.get("净资产收益率(%)")),
                    "revenue_yoy": _to_float(row.get("主营业务收入增长率(%)")),
                    "profit_yoy": _to_float(row.get("净利润增长率(%)")),
                    # 东财该接口"销售毛利率(%)"列为空，用"主营业务利润率(%)"替代（100%有值，口径近似）
                    "gross_margin": _to_float(row.get("主营业务利润率(%)")),
                    "debt_ratio": _to_float(row.get("资产负债率(%)")),
                }
            )
        return records

    # ---------- 估值序列 ----------

    @retry(max_tries=3)
    def get_valuation(self, symbol: str, ts_code: str, indicators: list[str] | None = None,
                      period: str = "近三年") -> list[dict]:
        """估值序列（百度）。indicators: pe_ttm / pb / ps_ttm。

        period: 近三年（初始全量）/ 近一月（日常刷新，大幅减少请求量）
        """
        indicators = indicators or ["市盈率(TTM)", "市净率"]
        records = []
        for ind in indicators:
            self._throttle()
            try:
                df = ak.stock_zh_valuation_baidu(symbol=symbol, indicator=ind, period=period)
            except Exception as exc:  # noqa: BLE001
                logger.warning("估值 %s %s 失败: %s", symbol, ind, exc)
                continue
            if df is None or df.empty:
                continue
            code = "pe_ttm" if "市盈率" in ind else "pb" if "市净率" in ind else "ps_ttm"
            for _, row in df.iterrows():
                d = str(row.get("date", ""))[:10]
                records.append(
                    {
                        "ts_code": ts_code,
                        "indicator": code,
                        "trade_date": d,
                        "value": _to_float(row.get("value")),
                    }
                )
        return records
