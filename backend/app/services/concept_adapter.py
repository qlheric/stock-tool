"""东财概念板块数据适配器（push2 clist 直连，2026-08-26 新增）。

为何自实现直连：项目原有概念数据走 akshare（同花顺 concept_daily）；但 akshare 的
东财概念接口（stock_board_concept_name_em/_cons_em）在当前环境实测失败
（RemoteDisconnected），而 push2.eastmoney.com 的 clist 直连稳定可用
（概念列表 total=504、成分股均返回）。故本 adapter 用 requests 直连东财 clist。

提供：
- fetch_concept_boards()   东财概念板块列表（BK码/名称/涨幅/领涨/涨跌家数）
- fetch_concept_members(bk_code)   某概念板块成分股（代码/名称/涨幅）

沿用项目 15s 超时全局 patch（app/collectors/_timeout_patch.py）+ 节流防封。
"""
import json
import time

import requests

from app.collectors.base import retry
from app.core.logging import get_logger

logger = get_logger("concept_adapter", "data")

# 东财 push2delay clist 接口（延迟行情服，免费弱风控；主域 push2 当前IP被断开——2026-08-26实测）
_CLIST_URL = "https://push2delay.eastmoney.com/api/qt/clist/get"
# 概念板块过滤：m:90 + t:3
_CONCEPT_FS = "m:90+t:3+f:!50"

# 字段（f 码）：f12 代码 / f14 名称 / f2 最新价 / f3 涨跌幅 / f128 领涨股名 / f136 涨跌家数比 / f152 板块总市值
_BOARD_FIELDS = "f12,f14,f2,f3,f128,f136,f152"


def _em_get(url: str) -> dict | None:
    """东财封装请求（带 UA/Referer + 重试），失败返回 None。"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": "https://quote.eastmoney.com/",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        return json.loads(resp.text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("东财 clist 请求失败 %s: %s", url[:80], exc)
        return None


def _f(value) -> float | None:
    try:
        if value is None or str(value).strip() in ("", "-", "--", "nan", "None"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value) -> int | None:
    v = _f(value)
    return int(v) if v is not None else None


@retry(max_tries=3)
def fetch_concept_boards() -> list[dict]:
    """东财概念板块列表（全量，分页拉取）。"""
    boards = []
    pn = 1
    while True:
        url = (
            f"{_CLIST_URL}?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3"
            f"&fs={_CONCEPT_FS}&fields={_BOARD_FIELDS}"
        )
        data = _em_get(url)
        if not data:
            break
        rows = (data.get("data") or {}).get("diff") or []
        if not rows:
            break
        for r in rows:
            boards.append({
                "concept_code": str(r.get("f12", "")).strip(),
                "concept_name": str(r.get("f14", "")).strip(),
                "pct_chg": _f(r.get("f3")),
                "lead_stock": str(r.get("f128", "")).strip(),
                "up_down": str(r.get("f136", "")).strip(),
                "total_mv": _f(r.get("f152")),
            })
        total = (data.get("data") or {}).get("total", 0) or 0
        if len(boards) >= total or len(rows) < 100:
            break
        pn += 1
        time.sleep(0.5)  # 节流防封
    logger.info("东财概念板块列表: %d 个", len(boards))
    return boards


@retry(max_tries=3)
def fetch_concept_members(bk_code: str) -> list[dict]:
    """某东财概念板块成分股（代码/名称/涨幅）。分页间 sleep 加大防封。"""
    members = []
    pn = 1
    while True:
        url = (
            f"{_CLIST_URL}?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3"
            f"&fs=b:{bk_code}+f:!50&fields=f12,f14,f2,f3"
        )
        data = _em_get(url)
        if not data:
            break
        rows = (data.get("data") or {}).get("diff") or []
        if not rows:
            break
        for r in rows:
            members.append({
                "symbol": str(r.get("f12", "")).strip(),
                "name": str(r.get("f14", "")).strip(),
                "pct_chg": _f(r.get("f3")),
            })
        total = (data.get("data") or {}).get("total", 0) or 0
        if len(members) >= total or len(rows) < 100:
            break
        pn += 1
        time.sleep(0.8)  # 分页节流加大（>0.4，防封）
    return members
