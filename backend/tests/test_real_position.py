"""真实持仓服务单元测试：买入加权成本 / 部分卖出 / 全卖关闭 / 参数校验。"""
import pytest

from app.services.real_position_service import buy, delete_position, sell, set_stop


@pytest.fixture(autouse=True)
def _cleanup_db(test_db_guard):
    """每个测试后清理测试数据（模块级，对所有类生效）。

    注意：600519/000001 是**真实股票代码**（服务只接受真实代码），故无法用测试前缀隔离——
    靠 conftest 强制测试库 + 本 fixture 的 test_db_guard 双保险，绝不落在生产库上。
    """
    yield
    from app.core.database import SessionLocal
    from app.models.real_position import RealPosition, RealTrade

    db = SessionLocal()
    try:
        test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
        db.query(RealTrade).filter(RealTrade.symbol.in_(["600519", "000001"])).delete()
        db.query(RealPosition).filter(RealPosition.symbol.in_(["600519", "000001"])).delete()
        db.commit()
    finally:
        db.close()


class TestBuy:
    def test_invalid_params(self):
        assert "error" in buy("600519", 0, 100)
        assert "error" in buy("600519", 10.0, 0)
        assert "error" in buy("", 10.0, 100)

    def test_unknown_stock(self):
        assert "error" in buy("999999", 10.0, 100)

    def test_first_buy(self):
        r = buy("600519", 1500.0, 100, trade_date="2026-08-14")
        assert "error" not in r
        assert r["qty"] == 100
        assert r["avg_cost"] == pytest.approx(1500.0, abs=0.01)

    def test_add_position_weighted_cost(self):
        buy("600519", 1500.0, 100, trade_date="2026-08-14")
        r = buy("600519", 1600.0, 100, trade_date="2026-08-15")
        assert r["qty"] == 200
        # 加权成本 (1500*100 + 1600*100)/200 = 1550
        assert r["avg_cost"] == pytest.approx(1550.0, abs=0.01)


class TestSell:
    def test_sell_partial(self):
        buy("600519", 1500.0, 200, trade_date="2026-08-14")
        r = sell("600519", 1600.0, 100, trade_date="2026-08-15", reason="止盈一半")
        assert "error" not in r
        assert r["closed"] is False
        assert r["remain_qty"] == 100
        assert r["pnl"] == pytest.approx(10000.0, abs=0.01)  # (1600-1500)*100
        assert r["pnl_pct"] == pytest.approx(6.67, abs=0.01)

    def test_sell_all_closes(self):
        buy("600519", 1500.0, 100, trade_date="2026-08-14")
        r = sell("600519", 1450.0, 100, trade_date="2026-08-15", reason="止损")
        assert r["closed"] is True
        assert r["pnl"] == pytest.approx(-5000.0, abs=0.01)

    def test_sell_more_than_hold(self):
        buy("600519", 1500.0, 100, trade_date="2026-08-14")
        r = sell("600519", 1500.0, 200, trade_date="2026-08-15")
        assert "error" in r

    def test_sell_no_position(self):
        r = sell("000001", 10.0, 100, trade_date="2026-08-15")
        assert "error" in r


class TestStop:
    def test_set_stop(self):
        r = buy("600519", 1500.0, 100, trade_date="2026-08-14")
        rid = r["id"]
        s = set_stop(rid, 1400.0)
        assert "error" not in s
        assert s["stop_price"] == 1400.0
        s2 = set_stop(rid, None)
        assert s2["stop_price"] is None


class TestCleanup:
    """删除持仓记录。"""

    def test_delete_position(self):
        r = buy("600519", 1500.0, 100, trade_date="2026-08-14")
        d = delete_position(r["id"])
        assert d.get("deleted") is True
