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
import hashlib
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


class EmClistTransportError(ConnectionError):
    """东财 clist **连接层**失败（连接被断 / 超时 / HTTP 错）—— 传输类：该重试、该计入该源熔断。

    与 `SourceFormatError`（解析/接口改版 —— 重试无意义）相对：本异常的成因是"源不可达"，
    正是 `@retry` ＋ 按源熔断（`app/collectors/base.py`）为之设计的场景。

    🔴 只允许**成员链**（`fetch_concept_members`）抛本异常。板块列表链（`_fetch_boards_em`）
    **必须**保持"首败即 `break`"：第一页失败就抛会把已成功的同花顺/新浪行情一起压掉
    （`concept_board` 当日 0 行）—— 见 2026-09-29 派单的反例警告。
    """


def _em_get(url: str, strict: bool = False) -> dict | None:
    """东财封装请求（带 UA/Referer），失败返回 None。

    `strict=False`（默认 · 板块列表链）：失败**返回 `None`** ⇒ 调用方首败 `break` 收尾分页
    （`_fetch_boards_em` 依赖这一收尾方式，**勿改**）。
    `strict=True`（**成员链专用**）：失败**抛** `EmClistTransportError` ⇒
    `fetch_concept_members` 的 `@retry(max_tries=3)` 与按源熔断才真正生效。
    （2026-09-29 事故：异常被吞成 `None` ⇒ 首败 `break` 返 `[]` 不抛 ⇒ 重试/熔断**从未生效**。）
    """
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
        if strict:
            # 保留原始异常类型名（如 RemoteDisconnected）⇒ 告警文案能直接写出"源不可达"的证据
            raise EmClistTransportError("%s: %s" % (type(exc).__name__, exc)) from exc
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
def _ths_code(name: str) -> str:
    """同花顺该接口不给板块代码 ⇒ 用「T + 名称 md5 前 8 位」做**源内稳定码**（9 字符，可复算）。"""
    return "T" + hashlib.md5(name.encode("utf-8")).hexdigest()[:8]


def is_em_bk_code(code) -> bool:
    """东财板块码形状 = `BK` + 数字（实测 `BK0816` / `BK1051`）。

    2026-09-25 实测（派单 `20260925-2300` §一.1）：把同花顺/新浪的合成码当东财码用，
    `fs=b:T810bb79e+f:!50` 返回的是 **`total=None, rows=0`** —— **不是报错、是空集**。
    ⇒ 码空间不一致的症状是「静默 0 命中」，任何靠异常来发现的判据都抓不到它。
    """
    s = str(code or "")
    return s[:2] == "BK" and s[2:].isdigit()


def fetch_em_board_code_map() -> dict:
    """东财板块列表的 `名称 → BK 码`（**跨源桥**）。失败或空 ⇒ 返回 `{}`。

    为什么要桥：成分股接口只认东财 `BK` 码，而板块列表自 2026-09-22 起首选
    `同花顺 → 新浪`（码是 `T+md5`）⇒ 两个码空间不相交。板块名是两侧共同字段，
    用它把合成码解析成 `BK` 码，成分股链才走得通。

    2026-09-29 新增：**桥完整性可见** —— 分页首败即 `break` 时桥只剩涨幅前 100，
    覆盖能力从 504 缩到 100 却只留一行 INFO。故与首次响应的 `data.total` 比对，
    不足即 `ERROR`（**只落日志、不新增推送**：跨源桥截断不致当日停摆，
    且推送面已有成员链停摆告警；`_notify_agent` 通道可用但此处刻意不接）。
    """
    try:
        boards, total = _fetch_boards_em()
    except Exception as exc:  # noqa: BLE001  桥不可用不能让成分股链直接崩
        logger.warning("东财板块列表获取失败（跨源桥不可用）: %s", exc)
        return {}
    out = {}
    for b in boards:
        name = str(b.get("concept_name") or "").strip()
        code = b.get("concept_code")
        if name and is_em_bk_code(code):
            out.setdefault(name, str(code))
    logger.info("东财板块码桥: %d 个名称 → BK 码", len(out))
    if total and len(boards) < total:
        logger.error(
            "桥不完整 %d/%d：东财 clist 分页未取全（某页失败即 break）⇒ 跨源桥窗口被截断，"
            "超出该窗口的板块名解析不到 BK 码，当日不可采（本日板块数见上游源链）",
            len(boards), total,
        )
    return out


def _fetch_boards_ths() -> list[dict]:
    """同花顺概念资金流（首选源：一次调用给全字段）。"""
    import akshare as ak

    df = ak.stock_fund_flow_concept(symbol="即时")
    out: list[dict] = []
    for _, r in df.iterrows():
        name = str(r.get("行业", "")).strip()
        if not name:
            continue
        out.append({
            "concept_code": _ths_code(name),
            "concept_name": name,
            "pct_chg": _f(r.get("行业-涨跌幅")),
            "lead_stock": str(r.get("领涨股", "")).strip(),
            "up_down": "",
            "total_mv": None,
            "source": "ths",
        })
    return out


def _fetch_boards_sina() -> list[dict]:
    """新浪概念板块（备用源：涨跌幅 + 领涨股名）。"""
    import akshare as ak

    df = ak.stock_sector_spot(indicator="概念")
    out: list[dict] = []
    for _, r in df.iterrows():
        name = str(r.get("板块", "")).strip()
        if not name:
            continue
        out.append({
            "concept_code": _ths_code(name),
            "concept_name": name,
            "pct_chg": _f(r.get("涨跌幅")) if _f(r.get("涨跌幅")) is not None else None,
            "lead_stock": str(r.get("股票名称", "")).strip(),
            "up_down": "",
            "total_mv": None,
            "source": "sina",
        })
    return out


def _fetch_boards_em() -> tuple[list[dict], int]:
    """东财概念板块列表（原实现 · 全量分页）。返回 `(板块列表, 首次响应的 data.total)`。

    ⚠️ **分页首败即 `break`** 是**有意为之**（本函数同时是 `fetch_concept_boards` 的兜底源）：
    失败时返回已取到的部分，由源链上游决定降级；**不能**改成抛异常 ——
    否则第一页失败即抛会把已成功的同花顺/新浪行情一起压掉（`concept_board` 当日 0 行）。

    代价 = 桥被截断成涨幅前 100 ⇒ 第二个返回值专供 `fetch_em_board_code_map` 报出
    「桥不完整 N/total」（2026-09-29：283/333「无法映射」多半就是这个窗口太小）。
    """
    boards = []
    total = 0  # 首次响应（pn=1）的 data.total = 全量条数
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
        page_total = (data.get("data") or {}).get("total", 0) or 0
        if pn == 1:
            total = page_total
        if len(boards) >= page_total or len(rows) < 100:
            break
        pn += 1
        time.sleep(0.5)  # 节流防封
    logger.info("东财概念板块列表: %d 个（首响应 total=%s）", len(boards), total)
    return boards, total


def fetch_concept_boards() -> list[dict]:
    """板块行情列表（**源链**：同花顺 → 新浪 → 东财 clist）。

    2026-09-22 修：东财 push2 全域被风控（亲测 delay/push2/82.push2 全 RemoteDisconnected）
    ⇒ 单源 = 停更（concept_board 曾停在 09-18，屏上「板块行情」把 4 天前的涨幅当今天显示）。
    改源链后任一源可用即不空手；**每次都会 INFO 打出命中的源**，便于事后归因。
    """
    for label, fn in (("同花顺资金流", _fetch_boards_ths), ("新浪概念", _fetch_boards_sina)):
        try:
            rows = fn()
            if rows:
                logger.info("板块行情源=%s: %d 个", label, len(rows))
                return rows
            logger.warning("板块行情源=%s 返回 0 条 ⇒ 试下一源", label)
        except Exception as exc:  # noqa: BLE001
            logger.warning("板块行情源=%s 失败: %s", label, exc)
    logger.warning("板块行情：源链全失败 ⇒ 回退东财 clist（本环境多不通）")
    return _fetch_boards_em()[0]


@retry(max_tries=3)
def fetch_concept_members(bk_code: str) -> list[dict]:
    """某东财概念板块成分股（代码/名称/涨幅）。分页间 sleep 加大防封。

    2026-09-29 修（**只动成员链**）：`_em_get` 走 `strict=True` —— 连接层失败**抛**
    `EmClistTransportError`，使本函数的 `@retry(max_tries=3)` 与按源熔断真正生效。
    改前：`_em_get` 吞异常返 `None` ⇒ 首败 `break` 返 `[]` 不抛 ⇒ 重试/熔断**从未生效**
    （全天 21 行 RemoteDisconnected、而「数据源调用失败(第 N/3 次)」0 行）。
    """
    members = []
    pn = 1
    while True:
        url = (
            f"{_CLIST_URL}?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3"
            f"&fs=b:{bk_code}+f:!50&fields=f12,f14,f2,f3"
        )
        data = _em_get(url, strict=True)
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
