"""预警服务单元测试（使用独立测试数据库，不污染开发库）。"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.alert import AlertRecord, AlertRule
from app.services import alert_service

# 测试专用内存库
TEST_ENGINE = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
TEST_SESSION = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _patch_db(monkeypatch):
    from app.core import database as db_module

    monkeypatch.setattr(db_module, "engine", TEST_ENGINE)
    monkeypatch.setattr(db_module, "SessionLocal", TEST_SESSION)
    monkeypatch.setattr(alert_service, "SessionLocal", TEST_SESSION)
    # 建表
    from app.core.database import Base

    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def _make_rule(**overrides):
    base = dict(
        ts_code="000001.SZ", symbol="000001", name="测试规则",
        cond_type="price", params={"op": "gt", "value": 10.0},
        channels=["inapp"], cooldown_minutes=30,
    )
    base.update(overrides)
    return alert_service.create_rule(**base)


class TestCRUD:
    def test_create_and_list(self):
        rule = _make_rule()
        assert rule.id > 0
        rules = alert_service.list_rules()
        assert len(rules) == 1
        assert rules[0]["cond_type"] == "price"
        assert rules[0]["params"]["value"] == 10.0

    def test_update(self):
        rule = _make_rule()
        updated = alert_service.update_rule(rule.id, enabled=0, params={"op": "lt", "value": 5})
        assert updated["enabled"] is False
        assert updated["params"] == {"op": "lt", "value": 5}

    def test_delete(self):
        rule = _make_rule()
        assert alert_service.delete_rule(rule.id) is True
        assert alert_service.delete_rule(rule.id) is False
        assert alert_service.list_rules() == []


class TestCooldown:
    def test_cooldown_blocks_repeat(self):
        """冷却期内重复判定不触发（用指标类规则，mock 数据评估命中）。"""
        from app.services.alert_service import _check_single

        _make_rule(cooldown_minutes=30)
        now = dt.datetime(2026, 8, 14, 10, 0, 0)
        rule1 = alert_service.list_rules()[0]

        # mock _evaluate_rule 恒命中，隔离冷却逻辑
        original = alert_service._evaluate_rule
        alert_service._evaluate_rule = lambda rule: (True, "测试触发")
        try:
            # 第一次：无 last_triggered_at -> 触发
            assert _check_single(rule1, now) is True
            # 第二次（同刻）：冷却中 -> 不触发
            rule2 = alert_service.list_rules()[0]
            assert _check_single(rule2, now) is False
        finally:
            alert_service._evaluate_rule = original

    def test_cooldown_expired_retriggers(self):
        """冷却期过后可再次触发。"""
        from app.services.alert_service import _check_single

        _make_rule(cooldown_minutes=30)
        now = dt.datetime(2026, 8, 14, 10, 0, 0)
        original = alert_service._evaluate_rule
        alert_service._evaluate_rule = lambda rule: (True, "测试触发")
        try:
            assert _check_single(alert_service.list_rules()[0], now) is True
            # 31 分钟后：冷却已过 -> 再次触发
            later = now + dt.timedelta(minutes=31)
            assert _check_single(alert_service.list_rules()[0], later) is True
        finally:
            alert_service._evaluate_rule = original
