"""P3 战法知识库服务单元测试（独立内存库，不污染开发库）。

覆盖：内置战法种子写入（幂等）/ 字段完整性 / 全量查询排序 / 流派过滤 / 流派去重。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.knowledge import StrategyKnowledge
from app.services import knowledge_service

TEST_ENGINE = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
TEST_SESSION = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _patch_db(monkeypatch):
    from app.core import database as db_module

    monkeypatch.setattr(db_module, "SessionLocal", TEST_SESSION)
    monkeypatch.setattr(knowledge_service, "SessionLocal", TEST_SESSION)
    from app.core.database import Base

    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def test_seed():
    """首次 seed 返回 8 条，再次调用幂等返回 0。"""
    assert knowledge_service.seed_knowledge_if_empty() == 8
    assert knowledge_service.seed_knowledge_if_empty() == 0


def test_seed_fields():
    """SEED_KNOWLEDGE 每条都含 key/name/category/env/entry/stop/exit/risk 且非空。"""
    for item in knowledge_service.SEED_KNOWLEDGE:
        for field in ("key", "name", "category", "env", "entry", "stop", "exit", "risk"):
            assert item.get(field), f"字段 {field} 不能为空：{item.get('key')}"


def test_get_all():
    """get_knowledge() 返回 8 条且按 sort_order 升序。"""
    rows = knowledge_service.get_knowledge()
    assert len(rows) == 8
    orders = [r["sort_order"] for r in rows]
    assert orders == sorted(orders)


def test_filter_category():
    """get_knowledge(category="纪律") 只返回该流派（≥2 条）。"""
    rows = knowledge_service.get_knowledge(category="纪律")
    assert len(rows) >= 2
    assert all(r["category"] == "纪律" for r in rows)


def test_categories():
    """去重后流派列表非空且含 "龙头战法"。"""
    rows = knowledge_service.get_knowledge()
    categories = sorted({r["category"] for r in rows})
    assert categories
    assert "龙头战法" in categories
