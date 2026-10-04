"""价格类预警「实时价优先 · 降级带标注」测试（派单 `20261002-2221` · r513）。

覆盖该单 §三 五条：
  1) 阳性：实时价已跌破 / 日K未跌破 ⇒ **改后触发**、**改前不触发**；
  2) 阴性：实时与日K均未跌破 ⇒ 不得触发；
  3) 能红：打桩实时源为 None ⇒ 断言 `price_source == 'realtime'` **必红**，且走**带标注**的日K降级；
  4) 边界：实时源抛异常 ⇒ 不崩，降级带标注；
（5「不回归」由 `pytest -k "alert or realtime or scheduler"` 改前改后对照，见交付回执。）

打桩口径：替换 `TencentQuoteAdapter.get_quotes`，**不打真网络**。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.kline import KlineDaily
from app.services import alert_service

TEST_ENGINE = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
TEST_SESSION = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _patch_db(monkeypatch):
    """独立内存库，不污染开发库（沿用 test_alert.py 口径）。"""
    from app.core import database as db_module

    monkeypatch.setattr(db_module, "engine", TEST_ENGINE)
    monkeypatch.setattr(db_module, "SessionLocal", TEST_SESSION)
    monkeypatch.setattr(alert_service, "SessionLocal", TEST_SESSION)
    from app.core.database import Base

    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def _seed_daily_close(ts_code="000001.SZ", close=12.60):
    """写一行日K（降级路径用）。"""
    db = TEST_SESSION()
    try:
        db.add(KlineDaily(ts_code=ts_code, trade_date="2026-09-30", close=close))
        db.commit()
    finally:
        db.close()


def _rule(op="lt", value=12.50, ts_code="000001.SZ"):
    return {"ts_code": ts_code, "symbol": ts_code.split(".")[0], "name": "r",
            "cond_type": "price", "params": {"op": op, "value": value}}


def _stub_realtime(monkeypatch, quotes):
    """打桩实时源；`quotes=None` 模拟「源不可用」。"""
    from app.collectors import tencent_quote_adapter as tqa

    monkeypatch.setattr(tqa.TencentQuoteAdapter, "get_quotes", lambda self, codes: quotes)


def test_positive_realtime_breaks_but_daily_does_not(monkeypatch):
    """阳性：实时 12.40 已跌破 12.50；日K 12.60 未跌破 ⇒ 改后触发、改前(仅日K)不触发。"""
    _seed_daily_close(close=12.60)
    _stub_realtime(monkeypatch, [{"symbol": "000001", "close": 12.40, "time": "2026-10-04 09:35:12"}])
    hit, content = alert_service._evaluate_rule(_rule())
    assert hit is True
    assert "实时" in content and "12.40" in content
    # —— 改前行为（实时源不可用 ⇒ 仅日K 12.60）：不触发
    _stub_realtime(monkeypatch, [])
    hit_old, _ = alert_service._evaluate_rule(_rule())
    assert hit_old is False
    # 且该路径确为「带标注的日K降级」
    pr = alert_service.get_price_for_alert("000001.SZ")
    assert pr["price_source"] == "daily_kline"
    assert pr["price"] == 12.60


def test_negative_neither_breaks(monkeypatch):
    """阴性：实时 12.60 与日K 12.60 均未跌破 ⇒ 不得触发。"""
    _seed_daily_close(close=12.60)
    _stub_realtime(monkeypatch, [{"symbol": "000001", "close": 12.60, "time": "2026-10-04 09:35:12"}])
    hit, _ = alert_service._evaluate_rule(_rule())
    assert hit is False


def test_red_stub_none_falls_back_to_tagged_daily(monkeypatch):
    """能红：打桩实时源返回 None ⇒ `price_source == 'realtime'` **必红**，且走带标注日K降级。

    红跑姿势：把下面 `!=` 改成 `==`（或把桩改成返回真行情），本测试即红 ⇒ 判据有分辨力。
    """
    _seed_daily_close(close=12.60)
    _stub_realtime(monkeypatch, None)  # 源返回 None ⇒ 降级
    pr = alert_service.get_price_for_alert("000001.SZ")
    assert pr["price_source"] != "realtime"          # ← 红跑时此处会变成 realtime ⇒ 断言失败
    assert pr["price_source"] == "daily_kline"
    assert pr["price"] == 12.60
    # 触发文本必须带「降级」标注（禁静默当实时价用）
    hit, content = alert_service._evaluate_rule(_rule(value=12.70))  # 12.60 < 12.70 ⇒ 触发
    assert hit is True
    assert "降级" in content and "日K" in content


def test_bound_realtime_source_raises(monkeypatch):
    """边界：实时源抛异常 ⇒ 不崩，降级走带标注日K。"""
    _seed_daily_close(close=12.60)

    def _boom(self, codes):
        raise RuntimeError("network down")

    from app.collectors import tencent_quote_adapter as tqa

    monkeypatch.setattr(tqa.TencentQuoteAdapter, "get_quotes", _boom)
    pr = alert_service.get_price_for_alert("000001.SZ")
    assert pr["price_source"] == "daily_kline"
    assert pr["price"] == 12.60


def test_no_price_at_all_returns_none(monkeypatch):
    """两端都无价 ⇒ price None、不触发（未知必须是未知，不编数）。"""
    _stub_realtime(monkeypatch, [])
    pr = alert_service.get_price_for_alert("999999.SZ")
    assert pr["price"] is None and pr["price_source"] is None
    hit, content = alert_service._evaluate_rule(_rule(ts_code="999999.SZ"))
    assert hit is False and content == ""
