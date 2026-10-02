"""P2 排雷：股权质押数据适配器（AkShare，全部实测可用）。

- stock_gpzy_pledge_ratio_em()        全市场质押比例（约 2294 行）✅
- stock_gpzy_pledge_ratio_detail_em() 股东级质押明细（约 12.6 万行）✅
- stock_gpzy_profile_em()             市场整体质押概况（635 行日度序列）✅

注意（README 关键点 3）：东财返回中文列名，row.get("中文列名") 因字节不匹配会返回
None —— 一律用位置索引 v = [row[c] for c in df.columns] 取值。
"""
import re

import akshare as ak

from app.collectors.base import BaseAdapter, retry
from app.core.logging import get_logger

logger = get_logger("pledge_adapter", "data")

# 日期字段的合规形状；不合规只计数告警，不抛（避免整批丢数据）
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _d(value) -> str:
    """安全转字符串：None / NaT / 'nan' / 占位符 ⇒ ''（空串）。

    名字沿革自"日期"，2026-10-03 起同时用作**参与去重键的文本列**的占位符清洗
    （institution，见 get_pledge_details）；两类字段对占位符的处理完全一致。

    2026-10-03 A4：原实现 `str(v).strip()` 会把 pandas 的 `NaT` 写成**字面量 'NaT'**，
    而 start_date 是幂等去重键的一部分（ingest_pledge.py:33-37）⇒ 真数据被"已存在"跳过、
    `order_by(end_date.desc())` 把 'NaT' 排最前、API 原样吐 'NaT'（DB 实测 2137 行）。

    返回 '' 而非 None：`PledgeDetail.start_date` / `PledgeRatio.trade_date` /
    `PledgeProfile.trade_date` 均为 `nullable=False`（models/pledge.py:23,54,68），
    写 None 会 IntegrityError。
    """
    if value is None:
        return ""
    s = str(value).strip()
    if s in ("", "-", "--", "nan", "NaN", "NaT", "None", "null"):
        return ""
    return s


def _check_dates(records: list[dict], keys: tuple[str, ...], source: str) -> int:
    """入库前日期形状自检：非 YYYY-MM-DD 的日期值计数并 WARNING，返回不合规个数。

    日期参与幂等去重键，形状不一致会让真数据被当成"已存在"或反之。
    """
    bad = [
        (r.get("symbol") or r.get("trade_date") or "", k, r.get(k))
        for r in records
        for k in keys
        if r.get(k) and not _DATE_RE.match(str(r[k]))
    ]
    if bad:
        logger.warning(
            "%s：%d 个日期字段不符合 YYYY-MM-DD（样例 %s）", source, len(bad), bad[:3]
        )
    return len(bad)


def _f(value) -> float | None:
    """安全转 float：None / 占位符（'-'、'--'、nan）→ None。"""
    try:
        if value is None or str(value).strip() in ("", "-", "--", "nan", "NaN"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value) -> int | None:
    """安全转 int（用于笔数/数量类字段）。"""
    v = _f(value)
    return int(v) if v is not None else None


class PledgeAdapter(BaseAdapter):
    """股权质押数据源适配器。限流间隔 1.0s，重试 2 次。"""

    name = "pledge"

    def __init__(self, rate_limit_interval: float = 1.0):
        super().__init__(rate_limit_interval=rate_limit_interval)

    @retry(max_tries=2)
    def get_pledge_ratios(self) -> list[dict]:
        """全市场质押比例。列序：0序号 1代码 2简称 3交易日期 4行业 5质押比例
        6质押股数 7质押市值 8质押笔数 9无限售股质押数 10限售股质押数 11近一年涨跌幅 12行业代码。"""
        self._throttle()
        df = ak.stock_gpzy_pledge_ratio_em()
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "symbol": str(v[1]).strip().zfill(6) if len(v) > 1 else "",
                "name": str(v[2]).strip() if len(v) > 2 else "",
                "trade_date": _d(v[3]) if len(v) > 3 else "",
                "industry": str(v[4]).strip() if len(v) > 4 else "",
                "pledge_ratio": _f(v[5]) if len(v) > 5 else None,  # 质押比例 %
                "pledge_shares": _f(v[6]) if len(v) > 6 else None,  # 质押股数（万股）
                "pledge_mv": _f(v[7]) if len(v) > 7 else None,  # 质押市值（万元）
                "pledge_count": _i(v[8]) if len(v) > 8 else None,  # 质押笔数
                "pledge_shares_unlimit": _f(v[9]) if len(v) > 9 else None,
                "pledge_shares_limit": _f(v[10]) if len(v) > 10 else None,
                "pct_1y": _f(v[11]) if len(v) > 11 else None,  # 近一年涨跌幅 %
            })
        _check_dates(records, ("trade_date",), "质押比例")
        return records

    @retry(max_tries=2)
    def get_pledge_details(self) -> list[dict]:
        """股东级质押明细。列序：0序号 1代码 2简称 3股东名称 4质押股份数量
        5占所持股份比例 6占总股本比例 7质押机构 8最新价 9质押日收盘价 10预估平仓线
        11质押开始日期 12质押结束日期 13状态。"""
        self._throttle()
        df = ak.stock_gpzy_pledge_ratio_detail_em()
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "symbol": str(v[1]).strip().zfill(6) if len(v) > 1 else "",
                "name": str(v[2]).strip() if len(v) > 2 else "",
                "holder": str(v[3]).strip() if len(v) > 3 else "",
                "pledge_shares": _f(v[4]) if len(v) > 4 else None,  # 质押股份数量
                "holder_ratio": _f(v[5]) if len(v) > 5 else None,  # 占所持股份比例 %
                "total_ratio": _f(v[6]) if len(v) > 6 else None,  # 占总股本比例 %
                # 2026-10-03：institution 参与幂等去重键（ingest_pledge.py:33-37），
                #   与日期字段同用 `_d()` 清洗占位符字面量（pandas NaN -> 'nan'）。
                #   否则 DB 存量 'nan' 513 行与上游 'nan' 互相"看不见" ⇒ 重复插入（A4 同族）。
                "institution": _d(v[7]) if len(v) > 7 else "",  # 质押机构
                "latest_price": _f(v[8]) if len(v) > 8 else None,  # 最新价
                "pledge_close": _f(v[9]) if len(v) > 9 else None,  # 质押日收盘价
                "est_close_line": _f(v[10]) if len(v) > 10 else None,  # 预估平仓线
                "start_date": _d(v[11]) if len(v) > 11 else "",  # 质押开始日期
                "end_date": _d(v[12]) if len(v) > 12 else "",  # 质押结束日期
                "status": str(v[13]).strip() if len(v) > 13 else "",  # 状态
            })
        _check_dates(records, ("start_date", "end_date"), "质押明细")
        return records

    @retry(max_tries=2)
    def get_pledge_profile(self) -> list[dict]:
        """市场整体质押概况日度序列。列序：0交易日期 1A股质押总比例 2质押公司数量
        3质押笔数 4质押总股数 5质押总市值 6沪深300指数 7涨跌幅。"""
        self._throttle()
        df = ak.stock_gpzy_profile_em()
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            v = [row[c] for c in df.columns]
            records.append({
                "trade_date": _d(v[0]) if len(v) > 0 else "",
                "total_ratio": _f(v[1]) if len(v) > 1 else None,  # A股质押总比例 %
                "company_count": _i(v[2]) if len(v) > 2 else None,  # 质押公司数量
                "deal_count": _i(v[3]) if len(v) > 3 else None,  # 质押笔数
                "total_shares": _f(v[4]) if len(v) > 4 else None,  # 质押总股数
                "total_mv": _f(v[5]) if len(v) > 5 else None,  # 质押总市值
                "idx300": _f(v[6]) if len(v) > 6 else None,  # 沪深300指数
                "idx_pct": _f(v[7]) if len(v) > 7 else None,  # 涨跌幅 %
            })
        _check_dates(records, ("trade_date",), "质押概况")
        return records
