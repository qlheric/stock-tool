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


# 估值长表列：库内 indicator 名 → daily_basic 宽表字段名
VALUATION_FIELDS = (("pe_ttm", "pe_ttm"), ("pb", "pb"), ("ps_ttm", "ps_ttm"))


def to_valuation_long(rows: list[dict], trade_date: str) -> list[dict]:
    """`daily_basic` 全市场宽表 → 估值长表（纯函数，便于单测）。

    入参 rows 每行形如 `{ts_code, trade_date, pe_ttm, pb, ps_ttm, ...}`（其余字段忽略）。
    规则：① 每只股票 × 3 个指标各一行；② **数值为空/非数则跳过该行**——
    绝不写 `value=None`（回填戒律 AGENTS v1.8.4①：取不到值保持原值，不用 None 覆盖）；
    ③ `trade_date` 一律用入参（官方行内 `trade_date` 已是 `YYYYMMDD`，直接取会与库内
    `YYYY-MM-DD` 格式不一致）。
    """
    out: list[dict] = []
    d = str(trade_date)[:10]
    for row in rows or []:
        ts_code = str(row.get("ts_code") or "").strip()
        if not ts_code:
            continue
        for indicator, field in VALUATION_FIELDS:
            raw = row.get(field)
            if raw is None:
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if value != value:  # NaN（float('nan') 自身不等于自身）
                continue
            out.append(
                {"ts_code": ts_code, "indicator": indicator, "trade_date": d, "value": value}
            )
    return out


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

    def _latest_shares(self) -> dict[str, dict]:
        """最近一个交易日全市场股本快照 {ts_code: {total_share, float_share}}，单位**万股**。

        ⚠️ 股本两列**不在 `stock_basic`**：该接口会**静默丢弃** `total_share/float_share`
        （实测 fields 被丢弃且不报错），旧实现据此 `or 0` ⇒ 两列恒为 0.0、定时任务重跑
        永远补不上。正确来源 = `daily_basic`。
        停牌股当日无记录 ⇒ 不返回该 ts_code（下游 `upsert` 用 `if rec.get(x)` 判空，
        0 不覆盖已有值，故缺口不会被写成 0）。
        """
        from datetime import datetime, timedelta

        today = datetime.now()
        # 20 天窗口：覆盖春节等最长休市，确保区间内必有交易日
        cal = self.trade_cal(
            _denorm_date((today - timedelta(days=20)).strftime("%Y%m%d")),
            _denorm_date(today.strftime("%Y%m%d")),
        )
        if not cal:
            return {}
        self._throttle()
        df = self._api().daily_basic(
            trade_date=_norm_date(max(cal)), fields="ts_code,total_share,float_share"
        )
        if df is None or df.empty:
            return {}
        return {r["ts_code"]: r for r in df.to_dict("records")}

    @retry(max_tries=3)
    def get_stock_list(self) -> list[dict]:
        """全量 A 股基础信息（含行业/上市日期/股本）——兼容早期接口。"""
        self._throttle()
        if not self.available:
            raise RuntimeError("Tushare 未配置 token")
        df = self._api().stock_basic(
            exchange="",
            list_status="L",
            fields="ts_code,symbol,name,industry,market,list_date",
        )
        shares = self._latest_shares()
        records = []
        for _, row in df.iterrows():
            ts_code = str(row["ts_code"])
            sh = shares.get(ts_code) or {}
            records.append(
                {
                    "ts_code": ts_code,
                    "symbol": str(row["symbol"]).zfill(6),
                    "name": str(row["name"]).strip(),
                    "industry": str(row.get("industry") or ""),
                    "market": str(row.get("market") or ""),
                    # 8 位 YYYYMMDD → 库内既有格式 YYYY-MM-DD（原 `[:10]` 对 8 位串是空操作）
                    "list_date": _denorm_date(str(row.get("list_date") or "")),
                    "total_share": float(sh.get("total_share") or 0),
                    "float_share": float(sh.get("float_share") or 0),
                }
            )
        logger.info("Tushare 股票列表获取完成，共 %d 只（股本 %d 只有值）",
                    len(records), len(shares))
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
    def valuation_long(self, trade_date: str) -> list[dict]:
        """某交易日全市场估值**长表**：`(ts_code, indicator, trade_date, value)`。

        形态转换（2026-09-16 派单 20260916-1155 ①）：百度链路「逐股 × 逐指标」需
        5,543 × 2 次请求/日，改为 `daily_basic` **单次调用拿全市场**（约 5,000 行 ×
        3 指标），请求量下降 4 个数量级；顺带补齐百度链路从未采过的 `ps_ttm`。
        """
        rows = self.daily_basic(trade_date)
        return to_valuation_long(rows, trade_date)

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
    def forecast(self, ann_date: str) -> list[dict]:
        """某公告日全市场业绩预告（一次调用全市场，无需 ts_code）。

        实测（2000 积分档）：`forecast(ann_date=YYYYMMDD)` 返回该日全部预告
        （约 10~30 行）；不支持按 start/end 公告日范围批量（需 ann_date 或 ts_code 单点）。
        字段含 ann_date（公告日，point-in-time 铁律）与 end_date（报告期）、
        p_change_min/max（净利变动幅度%）、net_profit_min/max（预告净利，万元）、
        last_parent_net（去年同期净利，万元）、first_ann_date（首次公告日）、update_flag。
        """
        self._throttle()
        df = self._api().forecast(ann_date=_norm_date(ann_date))
        return df.to_dict("records") if df is not None else []

    @retry(max_tries=3)
    def express(self, ann_date: str) -> list[dict]:
        """某公告日全市场业绩快报（一次调用全市场，无需 ts_code）。

        实测（2000 积分档）：`express(ann_date=YYYYMMDD)` 返回该日全部快报
        （通常 0~2 行）；字段含 ann_date/end_date、revenue（营收）、n_income（净利）、
        yoy_net_profit（净利同比差额）、diluted_eps/roe、bps、update_flag。
        """
        self._throttle()
        df = self._api().express(ann_date=_norm_date(ann_date))
        return df.to_dict("records") if df is not None else []

    @retry(max_tries=3)
    def balancesheet(self, ts_code: str, start: str, end: str) -> list[dict]:
        """资产负债表（逐股，实测不支持 period 全市场批量，需 ts_code）。

        字段（152 个）关键项：contract_liab 合同负债 / prepayment 预付款项 /
        adv_receipts 预收款项 / total_assets 总资产，单位均为**元**。
        ann_date = 公告日（point-in-time 铁律）。
        """
        self._throttle()
        df = self._api().balancesheet(
            ts_code=ts_code, start_date=_norm_date(start), end_date=_norm_date(end)
        )
        return df.to_dict("records") if df is not None else []

    @retry(max_tries=3)
    def cashflow(self, ts_code: str, start: str, end: str) -> list[dict]:
        """现金流量表（逐股，实测不支持 period 全市场批量，需 ts_code）。

        字段（97 个）关键项：c_pay_acq_const_fiolta 购建固定资产（CapEx 代理）/
        n_cashflow_act 经营现金流净额（OCF）/ net_profit 净利润 / free_cashflow 自由现金流，
        单位均为**元**。ann_date = 公告日（point-in-time 铁律）。
        """
        self._throttle()
        df = self._api().cashflow(
            ts_code=ts_code, start_date=_norm_date(start), end_date=_norm_date(end)
        )
        return df.to_dict("records") if df is not None else []


def get_adapter() -> TushareAdapter | None:
    """获取单例适配器；未配置 token 返回 None（调用方降级跳过）。"""
    if not (settings.tushare_token or "").strip():
        return None
    if get_adapter._instance is None:
        get_adapter._instance = TushareAdapter()
    return get_adapter._instance


get_adapter._instance = None
