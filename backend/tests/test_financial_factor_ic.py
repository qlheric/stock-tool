# -*- coding: utf-8 -*-
"""财务因子 IC 校验测试（任务13 IC 跑批前整改 P1 + P2 comp_type 实证修正）。

P1：空 ann_date 不参与截面（未来函数防御）；P2：income 不支持 period 全市场（tier 现实 ts_code
必填），fetch 必须逐股 income 补 comp_type（金融股不被 period 批量失败降级污染）。
IC 用内存 SQLite（不碰网络与生产库，防烧 tushare 配额）。
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.financial_factor import FinancialFactor
from app.models.kline import KlineDaily
from app.services.financial_factor_service import compute_factor_ic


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


def test_fetch_financial_factors_uses_per_stock_income(monkeypatch):
    """tier 现实：income 不支持 period 全市场（ts_code 必填），fetch 必须逐股 income 补 comp_type。

    fake 的 income 只接受 ts_code/start/end（无 period 批量能力）——若代码退回 period 批量会
    TypeError 直接失败。验证金融股 comp_type=2 逐股落库、未被 period 批量失败降级成 1。
    """
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)

    class FakeAdapter:
        def __init__(self):
            self.income_calls = []

        def fina_indicator(self, ts_code, start, end):
            return [{"ts_code": ts_code, "end_date": "20251231", "ann_date": "20260321",
                     "roe": 4.67, "grossprofit_margin": None, "netprofit_margin": 36.38,
                     "dt_netprofit_yoy": 2.8, "debt_to_assets": 90.9}]

        def income(self, ts_code, start, end):  # 只接受逐股 ts_code，无 period 批量能力
            self.income_calls.append(ts_code)
            return [{"ts_code": ts_code, "end_date": "20251231", "ann_date": "20260321", "comp_type": 2}]

    fake = FakeAdapter()
    import app.collectors.tushare_adapter as ta
    import app.services.financial_factor_service as ffs
    monkeypatch.setattr(ta, "get_adapter", lambda: fake)
    monkeypatch.setattr(ffs, "_sample_pool", lambda db, limit: ["000001.SZ", "000002.SZ"])
    monkeypatch.setattr(ffs, "SessionLocal", lambda: Session())

    try:
        result = ffs.fetch_financial_factors(limit=2)
        assert result["ok"] == 2
        assert fake.income_calls == ["000001.SZ", "000002.SZ"]  # 逐股 income，非 period 批量
        db = Session()
        row = db.query(FinancialFactor).filter_by(ts_code="000001.SZ").first()
        db.close()
        assert row is not None and row.comp_type == 2  # 金融股 comp_type 未降级为 1
    finally:
        Base.metadata.drop_all(bind=engine)
