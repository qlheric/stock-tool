"""资讯 / 财务 / 估值 ORM 模型（增强功能）。"""
from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class StockNews(Base):
    """个股新闻（东财 stock_news_em）。"""

    __tablename__ = "stock_news"
    __table_args__ = (
        UniqueConstraint("ts_code", "title", "publish_time", name="uq_news_ts_title_time"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    summary = Column(Text, default="")
    source = Column(String(50), default="")
    publish_time = Column(String(19), default="")
    url = Column(String(300), default="")
    sentiment_score = Column(Float, default=0.0)  # -100 ~ +100
    sentiment_label = Column(String(8), default="中性")  # 利好/中性/利空


class FinancialMetric(Base):
    """财务指标（东财 stock_financial_analysis_indicator，季度）。"""

    __tablename__ = "financial_metric"
    __table_args__ = (
        UniqueConstraint("ts_code", "report_date", name="uq_fin_ts_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    report_date = Column(String(10), nullable=False)  # 报告期 YYYY-MM-DD
    eps = Column(Float)  # 摊薄每股收益（元）
    bps = Column(Float)  # 每股净资产（元）
    roe = Column(Float)  # 净资产收益率 %
    revenue_yoy = Column(Float)  # 营业收入同比增长 %
    profit_yoy = Column(Float)  # 净利润同比增长 %
    gross_margin = Column(Float)  # 销售毛利率 %
    debt_ratio = Column(Float)  # 资产负债率 %


class ValuationDaily(Base):
    """估值序列（日度）。2026-09-16 起：`>= 2026-08-15` 用 Tushare daily_basic，更早为百度历史。"""

    __tablename__ = "valuation_daily"
    __table_args__ = (
        UniqueConstraint("ts_code", "indicator", "trade_date", name="uq_val_ts_ind_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ts_code = Column(String(16), nullable=False, index=True)
    indicator = Column(String(16), nullable=False)  # pe_ttm / pb / ps_ttm
    trade_date = Column(String(10), nullable=False)
    value = Column(Float)
    # L3 溯源列（2026-09-16 派单 20260916-1155 加）：tushare / baidu；
    # 断点（2026-08-15）之前的百度历史行保持 NULL（不追溯回填）。
    source = Column(String(16))
