# -*- coding: utf-8 -*-
"""财务因子 IC 校验测试（任务13 IC 跑批前整改 P1/P2）。

P1：空 ann_date 不参与截面（未来函数防御）；P2：_latest_period 最近报告期回退。
IC 用内存 SQLite（不碰网络与生产库，防烧 tushare 配额）。
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.financial_factor import FinancialFactor
from app.models.kline import KlineDaily
from app.services.financial_factor_service import _latest_period, compute_factor_ic


def test_latest_period_quarters():
    assert _latest_period("20260909") == "20260630"  # 9 月回退到最近季度末 6-30
    assert _latest_period("20260630") == "20260630"  # 季度末当天不变
    assert _latest_period("20260401") == "20260331"  # 4 月回退到 3-31
    assert _latest_period("20260115") == "20251231"  # 跨年回退到 12-31


def test_compute_factor_ic_excludes_empty_ann_date():
    """空 ann_date 的股票不得参与截面：若误参与，其 roe=1000 + 反向收益会破坏单调 IC=1。"""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        # 3 只有效 ann_date 的股票：roe 与未来收益单调 → 截面 IC=1
        for ts, roe in (("000001.SZ", 1.0), ("000002.SZ", 2.0), ("000003.SZ", 3.0)):
            db.add(FinancialFactor(ts_code=ts, end_date="2025-12-31", ann_date="2026-03-31",
                                   comp_type=1, roe=roe))
        # 1 只空 ann_date 的股票：roe=1000 + 未来收益反向，若误参与会拉垮单调性
        db.add(FinancialFactor(ts_code="000999.SZ", end_date="2025-12-31", ann_date="",
                               comp_type=1, roe=1000.0))
        # K 线：截面日 2026-03-31 + 次日 2026-04-01（horizon=1）
        for ts, nxt in (("000001.SZ", 11.0), ("000002.SZ", 12.0), ("000003.SZ", 13.0),
                        ("000999.SZ", 1.0)):
            db.add(KlineDaily(ts_code=ts, trade_date="2026-03-31", close=10.0))
            db.add(KlineDaily(ts_code=ts, trade_date="2026-04-01", close=nxt))
        db.commit()

        result = compute_factor_ic("roe", horizons=(1,), min_stocks=3, db=db)
        assert result["horizons"][1]["n"] == 1
        assert abs(result["horizons"][1]["mean"] - 1.0) < 1e-9
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)
