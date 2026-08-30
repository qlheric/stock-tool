"""Tushare Pro 备用数据源适配器。

注意：需要 token（settings.tushare_token）。未配置时本适配器不可用，
调用方应降级到 AkShare 主源。财务数据（步骤 6+）将主要使用本源。
"""
from app.collectors.base import BaseAdapter, retry
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("tushare", "data")


class TushareAdapter(BaseAdapter):
    name = "tushare"

    def __init__(self):
        super().__init__(rate_limit_interval=0.5)
        if not settings.tushare_token:
            logger.warning("Tushare token 未配置，本适配器不可用（降级到 AkShare）")
            self._pro = None
        else:
            import tushare as ts

            ts.set_token(settings.tushare_token)
            self._pro = ts.pro_api()

    @property
    def available(self) -> bool:
        return self._pro is not None

    @retry(max_tries=3)
    def get_stock_list(self) -> list[dict]:
        """全量 A 股基础信息（含行业/上市日期/股本）。"""
        if not self.available:
            raise RuntimeError("Tushare 未配置 token")
        df = self._pro.stock_basic(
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
