"""交易日记服务单元测试（使用独立内存库，不污染开发库）。"""
import datetime as dt

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.services import journal_service

# 测试专用内存库
TEST_ENGINE = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
TEST_SESSION = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _patch_db(monkeypatch):
    from app.core import database as db_module

    monkeypatch.setattr(db_module, "engine", TEST_ENGINE)
    monkeypatch.setattr(db_module, "SessionLocal", TEST_SESSION)
    monkeypatch.setattr(journal_service, "SessionLocal", TEST_SESSION)
    # 建表
    from app.core.database import Base

    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


# ---------------- 纯函数 journal_stats ----------------

class TestJournalStats:
    def test_mixed_rows(self):
        """+5/-3/None/+1/-2 → 4 笔有效：胜率 50、均值 0.25、最大连亏 1。"""
        rows = [
            {"pnl_pct": 5},
            {"pnl_pct": -3},
            {"pnl_pct": None},
            {"pnl_pct": 1},
            {"pnl_pct": -2},
        ]
        s = journal_service.journal_stats(rows)
        assert s["total"] == 4
        assert s["win_count"] == 2
        assert s["loss_count"] == 2
        assert s["win_rate"] == 50.0
        assert s["avg_pnl"] == 0.25
        assert s["total_pnl"] == 1.0
        assert s["best"] == 5
        assert s["worst"] == -3
        assert s["max_loss_streak"] == 1

    def test_consecutive_losses(self):
        """连续亏损 3 笔 → max_loss_streak 3。"""
        rows = [{"pnl_pct": -1}, {"pnl_pct": -2}, {"pnl_pct": -3}]
        s = journal_service.journal_stats(rows)
        assert s["max_loss_streak"] == 3
        assert s["current_streak"] == 3

    def test_empty_list(self):
        """空列表安全返回全 0 骨架。"""
        s = journal_service.journal_stats([])
        assert s["total"] == 0
        assert s["win_count"] == 0
        assert s["loss_count"] == 0
        assert s["win_rate"] == 0.0
        assert s["avg_pnl"] == 0.0
        assert s["total_pnl"] == 0.0
        assert s["best"] == 0.0
        assert s["worst"] == 0.0
        assert s["max_loss_streak"] == 0
        assert s["current_streak"] == 0


# ---------------- 纯函数 loss_attribution ----------------

class TestLossAttribution:
    """亏损归因聚合纯函数测试。"""

    def _row(self, pnl, action="buy", mood=None, lesson=""):
        """构造一条日记行（pnl_pct/action/mood/lesson）。"""
        return {"pnl_pct": pnl, "action": action, "mood": mood, "lesson": lesson}

    def test_counts_and_average(self):
        """含亏损/盈利/None 行：loss_count/pct/total_loss/avg_loss 正确。"""
        rows = [
            self._row(-5),                # 亏
            self._row(3),                 # 盈
            self._row(None),              # None 计入 total，不算盈亏
            self._row(-2),                # 亏
            self._row(-8, action="sell"),  # 亏
        ]
        a = journal_service.loss_attribution(rows)
        assert a["total"] == 5
        assert a["loss_count"] == 3
        assert a["loss_pct"] == 60.0
        assert a["total_loss"] == -15.0
        assert a["avg_loss"] == -5.0

    def test_by_action(self):
        """buy 亏 2 笔 avg=-3.5；sell 亏 1 笔 avg=-8.0；observe 不出现。"""
        rows = [
            self._row(-5, "buy"),
            self._row(-2, "buy"),
            self._row(-8, "sell"),
        ]
        a = journal_service.loss_attribution(rows)
        assert a["by_action"]["buy"] == {"count": 2, "avg": -3.5}
        assert a["by_action"]["sell"] == {"count": 1, "avg": -8.0}
        assert "observe" not in a["by_action"]

    def test_by_mood(self):
        """亏损集中在 mood=4（贪婪时易亏，前端据此提示，后端只出数据）。"""
        rows = [
            self._row(-5, mood=4),
            self._row(-3, mood=4),
            self._row(-1, mood=4),
            self._row(-8, mood=2),
        ]
        a = journal_service.loss_attribution(rows)
        assert a["by_mood"][4] == {"count": 3, "avg": -3.0}
        assert a["by_mood"][2] == {"count": 1, "avg": -8.0}

    def test_loss_size(self):
        """-2/-5/-8 → small/mid/big 各 1。"""
        rows = [self._row(-2), self._row(-5), self._row(-8)]
        a = journal_service.loss_attribution(rows)
        assert a["loss_size"] == {"small": 1, "mid": 1, "big": 1}

    def test_top_lessons(self):
        """lesson 重复计数，取前 3，空 lesson 不统计。"""
        rows = [
            self._row(-5, lesson="追高"),
            self._row(-3, lesson="追高"),
            self._row(-8, lesson="追高"),
            self._row(-2, lesson="不止损"),
            self._row(-4, lesson="不止损"),
            self._row(-6, lesson="情绪化"),
            self._row(-9, lesson=""),
        ]
        a = journal_service.loss_attribution(rows)
        assert a["top_lessons"] == ["追高", "不止损", "情绪化"]

    def test_empty(self):
        """空输入返回全 0 骨架。"""
        a = journal_service.loss_attribution([])
        assert a["total"] == 0
        assert a["loss_count"] == 0
        assert a["loss_pct"] == 0.0
        assert a["total_loss"] == 0.0
        assert a["avg_loss"] == 0.0
        assert a["by_action"] == {}
        assert a["by_mood"] == {}
        assert a["loss_size"] == {"small": 0, "mid": 0, "big": 0}
        assert a["top_lessons"] == []


# ---------------- DB 函数（内存库） ----------------

class TestJournalCRUD:
    def test_create_and_list(self):
        row = journal_service.create_journal(trade_date="2026-08-15", symbol="000001", action="buy")
        assert row["id"] > 0
        assert row["created_at"]  # created_at 自动填充
        items = journal_service.list_journals()
        assert len(items) == 1
        assert items[0]["symbol"] == "000001"

    def test_update(self):
        row = journal_service.create_journal(trade_date="2026-08-15", symbol="000001", action="buy")
        updated = journal_service.update_journal(row["id"], action="sell", review="止盈卖出")
        assert updated["action"] == "sell"
        assert updated["review"] == "止盈卖出"

    def test_delete(self):
        row = journal_service.create_journal(trade_date="2026-08-15", symbol="000001")
        assert journal_service.delete_journal(row["id"]) is True
        assert journal_service.delete_journal(row["id"]) is False
        assert journal_service.list_journals() == []

    def test_action_filter(self):
        journal_service.create_journal(trade_date="2026-08-15", symbol="000001", action="buy")
        journal_service.create_journal(trade_date="2026-08-15", symbol="000002", action="sell")
        buys = journal_service.list_journals(action="buy")
        assert len(buys) == 1
        assert buys[0]["symbol"] == "000001"
        assert journal_service.list_journals(action="observe") == []

    def test_get_journal_stats_recent_window(self):
        """只统计近 N 天（trade_date >= 今天-N）。"""
        today = dt.date.today().isoformat()
        recent = (dt.date.today() - dt.timedelta(days=10)).isoformat()
        old = (dt.date.today() - dt.timedelta(days=200)).isoformat()
        journal_service.create_journal(trade_date=today, symbol="000001", pnl_pct=5.0)
        journal_service.create_journal(trade_date=recent, symbol="000002", pnl_pct=-3.0)
        journal_service.create_journal(trade_date=old, symbol="000003", pnl_pct=100.0)
        stats = journal_service.get_journal_stats(days=90)
        assert stats["total"] == 2
        assert stats["total_pnl"] == 2.0
        assert stats["best"] == 5.0
        assert stats["worst"] == -3.0
