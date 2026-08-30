"""P2 限售解禁适配器（东财 datacenter-web，全市场区间查询）。

东财 datacenter-web 通用接口（龙虎榜/解禁/融资融券共用）：
    https://datacenter-web.eastmoney.com/api/data/v1/get
解禁 reportName=RPT_LIFT_STAGE，按 FREE_DATE 区间翻页拉全量。

不继承 BaseAdapter：东财要求串行 + 会话复用 + 每次请求间隔 ≥1.2s 防封。
"""
import time

import requests

from app.core.logging import get_logger

logger = get_logger("unlock_adapter", "data")

_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36"
)
_PAGE_SIZE = 500  # 单页条数
_MAX_PAGES = 20  # 翻页上限，防异常死循环
_MIN_INTERVAL = 1.2  # 每次请求最小间隔（秒）


def _f(value) -> float | None:
    """安全转 float：空值/占位符返回 None。"""
    try:
        if value is None or str(value).strip() in ("", "-", "--", "nan", "NaN", "None"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


class UnlockAdapter:
    """限售解禁日历适配器（自管理 session 与节流，串行会话复用）。"""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": _UA})
        self._last = 0.0

    def _throttle(self) -> None:
        """距上次请求 <1.2s 则 sleep 补足，避免触发东财限流。"""
        elapsed = time.monotonic() - self._last
        if elapsed < _MIN_INTERVAL:
            time.sleep(_MIN_INTERVAL - elapsed)
        self._last = time.monotonic()

    def get_unlock_calendar(self, start_date: str, end_date: str) -> list[dict]:
        """拉取 [start_date, end_date] 区间的全市场解禁日历。

        每条转为 {"symbol","name","free_date","free_type","shares","able_shares","ratio"}；
        ratio（占总股本小数）乘 100 存百分比数值；shares/able_shares 单位万股存数字。
        任何页失败（含 403）不重试，直接返回已收集部分并记录 warning。
        """
        records: list[dict] = []
        page = 1
        while page <= _MAX_PAGES:
            self._throttle()
            params = {
                "reportName": "RPT_LIFT_STAGE",
                "columns": "ALL",
                "filter": f"(FREE_DATE>='{start_date}')(FREE_DATE<='{end_date}')",
                "pageNumber": page,
                "pageSize": _PAGE_SIZE,
                "sortColumns": "FREE_DATE",
                "sortTypes": 1,
                "source": "WEB",
                "client": "WEB",
            }
            try:
                resp = self.session.get(_URL, params=params, timeout=15)
                if resp.status_code == 403:
                    logger.warning("解禁接口 403 被封，停止翻页，已收集 %d 条", len(records))
                    break
                resp.raise_for_status()
                payload = resp.json()
            except Exception as exc:  # noqa: BLE001
                logger.warning("解禁接口第 %d 页请求失败: %s，返回已收集部分", page, exc)
                break

            data = ((payload.get("result") or {}).get("data")) or []
            if not data:
                break
            for row in data:
                ratio = _f(row.get("FREE_RATIO"))
                records.append({
                    "symbol": str(row.get("SECURITY_CODE") or "").zfill(6),
                    "name": str(row.get("SECURITY_NAME_ABBR") or "").strip(),
                    "free_date": str(row.get("FREE_DATE") or "")[:10],
                    "free_type": str(row.get("FREE_SHARES_TYPE") or "").strip(),
                    "shares": _f(row.get("FREE_SHARES")),
                    "able_shares": _f(row.get("ABLE_FREE_SHARES")),
                    "ratio": ratio * 100 if ratio is not None else None,
                })
            # 一页不足 pageSize 条说明已到尾页
            if len(data) < _PAGE_SIZE:
                break
            page += 1
        return records
