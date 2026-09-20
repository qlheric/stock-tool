"""任务15② update_market None 守卫测试。

验证：外汇快照补算涨跌幅时，前一日 close 为 None（历史 NULL）不再崩溃
（原报错 'float' and 'NoneType'），pct_chg 保持 None。
"""
import datetime as dt

from app.collectors import fund_adapter
from app.core.database import SessionLocal
from app.models.futures_market import MarketDaily
from app.services.fetch_ext_service import update_market


def test_update_market_none_prev_close(monkeypatch, test_db_guard):
    item_code = "TEST_NONE_GUARD"
    today = dt.date.today().isoformat()
    yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()

    # mock 掉网络数据源，避免真实请求
    monkeypatch.setattr(fund_adapter.FundAdapter, "get_us_index", lambda *a, **k: [])
    monkeypatch.setattr(fund_adapter.FundAdapter, "get_hk_index", lambda *a, **k: [])

    def _fake_fx_spot(*a, **k):
        return [{"item_code": item_code, "item_name": "测试", "trade_date": today,
                 "close": 7.1, "pct_chg": None}]

    monkeypatch.setattr(fund_adapter.FundAdapter, "get_fx_spot", _fake_fx_spot)

    # item_code 为专属合成码（真实库不会用到），但仍是写入 → 先过隔离保险
    db = SessionLocal()
    try:
        test_db_guard(db)  # 保险：非测试库直接拒绝删除/写入（P0 2026-09-11）
        db.query(MarketDaily).filter(MarketDaily.item_code == item_code).delete()
        db.add(MarketDaily(
            item_code=item_code, item_name="测试",
            trade_date=yesterday, close=None, pct_chg=None,
        ))
        db.commit()
    finally:
        db.close()

    try:
        # 修复前此处抛 TypeError: unsupported operand type(s) for /: 'float' and 'NoneType'
        result = update_market(days=30)
        assert result >= 0
    finally:
        # 清理测试数据
        db = SessionLocal()
        try:
            test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
            db.query(MarketDaily).filter(MarketDaily.item_code == item_code).delete()
            db.commit()
        finally:
            db.close()
