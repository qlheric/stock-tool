# -*- coding: utf-8 -*-
"""Tushare Pro 备用数据源适配器（2026-08-29 D9 扩展）。

用途：交易日历兜底源、股票列表交叉校验（新股捕捉）、估值指标交叉补强
（daily_basic 一次调用拿全市场 PE/PB/市值/换手）。

积分档位（官方：一年有效、不消耗不扣减）：
- 120 分免费：非复权日线、daily_basic、trade_cal、stock_basic（实测全可用）
- 2000 分（200 元/年，2026-09-01 已充值）：额外解锁财务接口（fina_indicator/income/balancesheet 等），
  限频放宽至约 200 次/分钟、每接口日总量约 10 万次（免费档为 1 次/小时）。
未配置 token 时调用方应降级到 AkShare 主源。
"""
from app.collectors.base import BaseAdapter, retry
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("tushare", "data")


def _norm_date(d: str) -> str:
    """YYYY-MM-DD → YYYYMMDD。"""
    return (d or "").replace("-", "")


def _denorm_date(d: str) -> str:
    """YYYYMMDD → YYYY-MM-DD。"""
    d = str(d or "")
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else d


class TushareAdapter(BaseAdapter):
    name = "tushare"

    def __init__(self, rate_limit_interval: float = 0.5):
        # 2000 积分档（2026-09-01 充值）：约 200 次/分钟（1 次/0.3s 顶格）、每接口日总量约 10 万次。
        # 取 0.5s/次（≈120 次/分钟）留约 40% 余量，防批量调用突发限频；
        # 失败重试由 @retry(max_tries=3) 指数退避兜底，无需在此额外处理。
        super().__init__(rate_limit_interval=rate_limit_interval)
        self._pro = None
        self._available = bool((settings.tushare_token or "").strip())
        if not self._available:
            logger.warning("Tushare token 未配置，本适配器不可用（降级到 AkShare）")

    @property
    def available(self) -> bool:
        return self._available

    def _api(self):
        if self._pro is None:
            if not self._available:
                raise RuntimeError("Tushare 未配置 token")
            import tushare as ts
            from tushare.pro import client as _ts_client

            # HTTPS 加固：官方 SDK 的 __http_url 类变量默认明文 http（api.waditu.com/dataapi），
            # token 随 POST 明文传输有嗅探风险。monkey-patch 为 https（实测端点可用）。
            # ponytail: 依赖私有名 _DataApi__http_url，tushare 升级改端点/变量名时失效，需回验。
            _ts_client.DataApi._DataApi__http_url = "https://api.waditu.com/dataapi"

            ts.set_token(settings.tushare_token)
            self._pro = ts.pro_api()
        return self._pro

    # ---------------- 基础接口（120 免费档） ----------------

    @retry(max_tries=3)
    def trade_cal(self, start: str, end: str) -> list[str]:
        """交易日列表（YYYY-MM-DD，仅 is_open=1）。"""
        self._throttle()
        df = self._api().trade_cal(
            exchange="SSE", start_date=_norm_date(start), end_date=_norm_date(end)
        )
        if df is None:
            return []
        return [
            _denorm_date(r["cal_date"])
            for _, r in df.iterrows()
            if r.get("is_open") == 1
        ]

    @retry(max_tries=3)
    def stock_basic(self) -> list[dict]:
        """全市场上市股票基础列表（ts_code/symbol/name/list_date/area/industry）。"""
        self._throttle()
        df = self._api().stock_basic(
            exchange="", list_status="L",
            fields="ts_code,symbol,name,area,industry,list_date",
        )
        return df.to_dict("records") if df is not None else []

    @retry(max_tries=3)
    def get_stock_list(self) -> list[dict]:
        """全量 A 股基础信息（含行业/上市日期/股本）——兼容早期接口。"""
        self._throttle()
        if not self.available:
            raise RuntimeError("Tushare 未配置 token")
        df = self._api().stock_basic(
            exchange="",
            list_status="L",
            fields="ts_code,symbol,name,industry,market,list_date,total_share,float_share",
        )
        records = []
        for _, row in df.iterrows():
            ts_code = str(row["ts_code"])
            records.append(
                {
                    "ts_code": ts_code,
                    "symbol": str(row["symbol"]).zfill(6),
                    "name": str(row["name"]).strip(),
                    "industry": str(row.get("industry") or ""),
                    "market": str(row.get("market") or ""),
                    "list_date": str(row.get("list_date") or "")[:10],
                    "total_share": float(row.get("total_share") or 0),
                    "float_share": float(row.get("float_share") or 0),
                }
            )
        logger.info("Tushare 股票列表获取完成，共 %d 只", len(records))
        return records

    @retry(max_tries=3)
    def daily_basic(self, trade_date: str) -> list[dict]:
        """某交易日全市场每日指标（PE/PB/PS/总市值/换手）——一次调用全市场。"""
        self._throttle()
        df = self._api().daily_basic(
            trade_date=_norm_date(trade_date),
            fields="ts_code,trade_date,close,pe_ttm,pb,ps_ttm,total_mv,circ_mv,turnover_rate",
        )
        return df.to_dict("records") if df is not None else []

    @retry(max_tries=3)
    def daily(self, ts_code: str, start: str, end: str) -> list[dict]:
        """单只股票日线（非复权）。"""
        self._throttle()
        df = self._api().daily(
            ts_code=ts_code, start_date=_norm_date(start), end_date=_norm_date(end)
        )
        return df.to_dict("records") if df is not None else []

    # ---------------- 财务接口（需 2000 积分；未升级时抛权限异常） ----------------

    @retry(max_tries=3)
    def fina_indicator(self, ts_code: str, start: str, end: str) -> list[dict]:
        """财务指标（ROE/毛利率/负债率/增速等）。"""
        self._throttle()
        df = self._api().fina_indicator(
            ts_code=ts_code, start_date=_norm_date(start), end_date=_norm_date(end)
        )
        return df.to_dict("records") if df is not None else []

    @retry(max_tries=3)
    def income(self, ts_code: str, start: str, end: str) -> list[dict]:
        """利润表。"""
        self._throttle()
        df = self._api().income(
            ts_code=ts_code, start_date=_norm_date(start), end_date=_norm_date(end)
        )
        return df.to_dict("records") if df is not None else []

    @retry(max_tries=3)
    def income_comp_type_map(self, period: str) -> dict[str, int]:
        """按报告期 period 批量拉全市场 comp_type（一次调用替代逐股 income），返回 {ts_code: comp_type}。

        同股同期多条（预告/快报/正式/更正）取最新 ann_date；ann_date 为空跳过（空公告日不可用于
        可见性判断，与 financial_factor_service 的 P1 空值兜底同口径）。不再依赖「返回按 ann_date
        降序」的源端顺序，改为显式取最大 ann_date。
        """
        self._throttle()
        df = self._api().income(period=period, fields="ts_code,comp_type,end_date,ann_date")
        if df is None or df.empty:
            return {}
        latest: dict[str, tuple[str, int]] = {}
        for r in df.to_dict("records"):
            ts_code = str(r.get("ts_code") or "").strip()
            ann = str(r.get("ann_date") or "").strip()
            ct = r.get("comp_type")
            if not ts_code or not ann or ct is None:
                continue
            try:
                ct = int(ct)
            except (TypeError, ValueError):
                continue
            if ts_code not in latest or ann > latest[ts_code][0]:
                latest[ts_code] = (ann, ct)
        return {ts: ct for ts, (_ann, ct) in latest.items()}


def get_adapter() -> TushareAdapter | None:
    """获取单例适配器；未配置 token 返回 None（调用方降级跳过）。"""
    if not (settings.tushare_token or "").strip():
        return None
    if get_adapter._instance is None:
        get_adapter._instance = TushareAdapter()
    return get_adapter._instance


get_adapter._instance = None
