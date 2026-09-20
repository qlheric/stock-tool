"""策略自我进化单元测试：记录/回填/提炼的纯逻辑与边界。"""
import pytest

from app.services.evolution_service import HIT_3D_THRESHOLD, MIN_SAMPLES, _next_kline


class TestConstants:
    def test_thresholds(self):
        assert HIT_3D_THRESHOLD == 3.0
        assert MIN_SAMPLES == 10


class TestNextKline:
    """_next_kline 边界（需要 DB，构造临时数据，用专属测试代码避免与其他测试冲突）。

    注意：必须用生产库不存在的 ts_code（曾用 603999.SH 被新股入库撞车——8-29 股票列表
    刷新新增该股真实 K 线后断言失败）。TEST00.SH 为专用合成代码。
    """

    CODE = "TEST00.SH"

    @pytest.fixture(autouse=True)
    def _cleanup(self, test_db_guard):
        yield
        from app.core.database import SessionLocal
        from app.models.kline import KlineDaily

        db = SessionLocal()
        try:
            test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
            db.query(KlineDaily).filter(KlineDaily.ts_code == self.CODE).delete()
            db.commit()
        finally:
            db.close()

    def test_offset_logic(self):
        from app.core.database import SessionLocal
        from app.models.kline import KlineDaily

        db = SessionLocal()
        try:
            dates = ["2026-08-10", "2026-08-11", "2026-08-12", "2026-08-13"]
            for i, d in enumerate(dates):
                db.add(KlineDaily(ts_code=self.CODE, trade_date=d, open=10 + i, close=10 + i))
            db.commit()
            k1 = _next_kline(db, self.CODE, "2026-08-10", 1)
            assert k1.trade_date == "2026-08-11"
            k3 = _next_kline(db, self.CODE, "2026-08-10", 3)
            assert k3.trade_date == "2026-08-13"
            kn = _next_kline(db, self.CODE, "2026-08-10", 5)
            assert kn is None  # 超出范围
        finally:
            db.close()


class TestRecordSkipNonTradeDay:
    def test_non_trade_day(self):
        from unittest import mock

        import app.services.evolution_service as es

        # 局部导入 → patch 源头模块
        with mock.patch("app.utils.trade_calendar.is_trade_day", return_value=False):
            r = es.record_daily_strategies()
            assert r.get("recorded") == 0
            assert "非交易日" in str(r)
