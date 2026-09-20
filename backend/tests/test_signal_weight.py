"""信号/关注接入进化权重测试：淘汰剔除、强化加权、达标报告。"""
import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.master_strategy import StrategySkillWeight
from app.services.master_strategy_service import get_master_dashboard


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
        db.query(StrategySkillWeight).delete()
        db.commit()
    finally:
        db.close()


def _set_weight(env: str, stype: str, weight: float, status: str):
    db = SessionLocal()
    try:
        db.add(
            StrategySkillWeight(
                environment=env, strategy_type=stype, weight=weight,
                status=status, sample_count=12, win_rate_3d=50.0,
                updated_round=1, last_updated="2026-08-19",
            )
        )
        db.commit()
    finally:
        db.close()


class TestSignalWeight:
    def test_collect_signals_with_weight(self):
        """信号收集：带权重字段且不抛错（淘汰策略被跳过）。"""


        from app.services.report_service import _collect_signals

        # 超跌反弹设为淘汰
        _set_weight("震荡", "screener_oversold_bounce", 0.3, "淘汰")
        items = _collect_signals(limit=10)
        assert isinstance(items, list)
        for it in items:
            # 淘汰策略（oversold_bounce）不应出现在信号里
            assert it.get("strategy") != "oversold_bounce" or it.get("weight", 1.0) >= 0.5


class TestWatchWeight:
    def test_watch_apply_weights(self):
        """明日关注：权重应用于 items（淘汰来源剔除）。"""
        from app.services.tomorrow_watch_service import build_tomorrow_watch

        _set_weight("震荡", "screener_breakout", 1.3, "强化")
        _set_weight("震荡", "screener_oversold_bounce", 0.3, "淘汰")
        r = build_tomorrow_watch(limit=10, date="2026-08-18")
        assert r["is_ready"] is True
        for it in r["items"]:
            if it.get("source") == "reversal_oversold":
                assert it.get("weight", 1.0) >= 0.5  # 淘汰来源被剔除


class TestGoalProgress:
    def test_goal_progress_structure(self):
        """中枢仪表盘含 goal_progress（达标进度）。"""
        dash = get_master_dashboard()
        gp = dash.get("goal_progress")
        assert gp is not None
        assert "target_win" in gp
        assert gp["target_win"] == 55.0
        assert "status" in gp


# 🔴 慢测试标记（2026-09-13 DSH 实测，加法专项）：本文件跑真选股/重活，
# 单文件耗时 >8 分钟（`run_screener` 单次实测 162 秒）。
# 默认 `pytest` 不跑它（见 backend/pyproject.toml 的 addopts = -m "not slow"）；
# 要跑本文件：`pytest tests/test_signal_weight.py -m slow`；要跑全部：`pytest -m ""`。
pytestmark = pytest.mark.slow
