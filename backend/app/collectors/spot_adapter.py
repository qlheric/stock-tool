"""实时快照多源适配：腾讯为主，新浪全量兜底。

腾讯快照（stock_zh_a_spot_tx）提供 27 字段（量比/主力净流入/5日主力/多周期涨幅），
是早盘宝/盘尾宝/微龙战法/资金概览/个股资金兜底的核心数据源，但为单一依赖。

新浪全量（stock_zh_a_spot）提供基础行情（最新价/涨跌幅/成交量），可做降级兜底：
腾讯失效时返回基础字段（资金类字段为 None），各功能优雅降级而非崩溃。

字段口径（统一后）：
- symbol/name/price/pct_chg/change：基础行情（腾讯+新浪都有）
- volume_ratio/turnover_rate/main_net_inflow/main_net_5d/pct_5d/pct_20d/pct_60d/pe_ttm/total_mv/float_mv：腾讯独有
"""
from app.core.logging import get_logger

logger = get_logger("spot_adapter", "data")


def _f(v):
    try:
        if v is None or str(v).strip() in ("", "-", "--"):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _fetch_tx() -> list[dict] | None:
    """腾讯实时快照（主源，27 字段）。失败返回 None。"""
    import akshare as ak

    df = ak.stock_zh_a_spot_tx()
    if df is None or df.empty:
        return None
    records = []
    stale_count = 0
    for _, row in df.iterrows():
        code = str(row["code"]).replace("sh", "").replace("sz", "").replace("bj", "")
        price = _f(row.get("zxj"))
        pct = _f(row.get("zdf"))
        vol = _f(row.get("volume"))
        # 僵尸报价检测：成交量=0 且 涨跌幅=0 → 北交所老码(43/83/87已迁移920)或停牌股
        # 两者都不该用于估值/选股（老码报价偏差可达 17%-100%+）
        is_stale = bool(vol is not None and vol == 0 and pct is not None and pct == 0)
        if is_stale:
            stale_count += 1
        records.append(
            {
                "symbol": code,
                "name": str(row["name"]),
                "price": price,
                "pct_chg": pct,
                "change": _f(row.get("zd")),
                "volume": vol,
                "volume_ratio": _f(row.get("lb")),
                "turnover_rate": _f(row.get("hsl")),
                "amount": _f(row.get("turnover")),
                "pe_ttm": _f(row.get("pe_ttm")),
                "main_net_inflow": _f(row.get("zljlr")),
                "main_net_5d": _f(row.get("zllr_d5")),
                "pct_5d": _f(row.get("zdf_d5")),
                "pct_20d": _f(row.get("zdf_d20")),
                "pct_60d": _f(row.get("zdf_d60")),
                "total_mv": _f(row.get("zsz")),
                "float_mv": _f(row.get("ltsz")),
                "is_stale": is_stale,
                "source": "tx",
            }
        )
    if stale_count:
        logger.warning("腾讯快照含 %d 只僵尸报价（停牌/已迁移废码），已打 is_stale 标记", stale_count)
    return records


def _fetch_sina() -> list[dict] | None:
    """新浪全量快照（兜底源，基础行情）。失败返回 None。"""
    import akshare as ak

    df = ak.stock_zh_a_spot()
    if df is None or df.empty:
        return None
    records = []
    for _, row in df.iterrows():
        code = str(row.get("代码", "")).replace("sh", "").replace("sz", "").replace("bj", "")
        if not code:
            continue
        records.append(
            {
                "symbol": code,
                "name": str(row.get("名称", "")),
                "price": _f(row.get("最新价")),
                "pct_chg": _f(row.get("涨跌幅")),
                "change": _f(row.get("涨跌额")),
                "volume": _f(row.get("成交量")),
                "volume_ratio": None,
                "turnover_rate": None,
                "amount": _f(row.get("成交额")),
                "pe_ttm": None,
                "main_net_inflow": None,
                "main_net_5d": None,
                "pct_5d": None,
                "pct_20d": None,
                "pct_60d": None,
                "total_mv": None,
                "float_mv": None,
                "is_stale": False,
                "source": "sina",
            }
        )
    return records


def fetch_spot(require_fund: bool = False) -> list[dict]:
    """获取全市场实时快照（腾讯主源，新浪兜底）。

    require_fund=True 时，若腾讯失败（资金字段不可用）则返回空列表，
    因为早盘宝/盘尾宝/微龙战法的核心逻辑依赖资金字段，降级后无意义。
    require_fund=False 时，腾讯失败降级新浪基础行情。

    ⚠ 返回 `[]` 是**源故障**信号，不是「今日无行情」：调用方据此判失败（2026-09-24 事故后
    的口径，见 `_proxy_guard.py`）—— 早盘宝扫到 0 只时必须告警，不得报「今日无入选股票」。
    """
    from app.collectors import _proxy_guard

    try:
        tx = _fetch_tx()
        if tx:
            logger.info("实时快照：腾讯源 %d 只", len(tx))
            return tx
        logger.error("腾讯快照返回空（无数据行）")
    except Exception as exc:  # noqa: BLE001
        logger.error("腾讯快照失败，尝试新浪兜底: %s", exc)

    try:
        sina = _fetch_sina()
        if sina:
            if require_fund:
                logger.warning("腾讯快照失败且需要资金字段，返回空（功能不可用）")
                return []
            logger.info("实时快照：新浪兜底 %d 只（资金字段缺失）", len(sina))
            return sina
        logger.error("新浪快照返回空（无数据行）")
    except Exception as exc:  # noqa: BLE001
        logger.error("新浪快照也失败: %s", exc)

    # 两源全灭 ⇒ 0 条。这是**源故障**，不是「今日无行情」。
    # 2026-09-24 事故：系统代理指向无监听端口，两源被 ProxyError 全灭，
    # 这里静默返回 0 条 ⇒ 上层把「一只都没扫到」读成「今日无入选股票」，全天零告警。
    logger.error(
        "实时快照：腾讯/新浪两源全部失败 ⇒ 返回 0 条（源故障，非「无行情」）；代理状态=%s",
        _proxy_guard.describe(),
    )
    return []
