"""策略自我进化中枢测试：汇总→验证→提炼→下发→轮次→返回机制。"""
import datetime as dt

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.evolution import StrategyEvolution
from app.models.master_strategy import EvolutionRound, MasterStrategy, StrategySkillWeight
from app.services.master_strategy_service import (
    _status_for,
    get_master_dashboard,
    get_strategy_weight,
    run_evolution_round,
)


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
        db.query(MasterStrategy).delete()
        db.query(StrategySkillWeight).delete()
        db.query(EvolutionRound).delete()
        db.query(StrategyEvolution).filter(StrategyEvolution.trade_date == "2026-08-15").delete()
        db.commit()
    finally:
        db.close()


def _seed_mock():
    """插入模拟回填数据（独立环境"测试"，与生产数据隔离）：
    强势突破高胜率、超跌反弹低胜率(24条触发淘汰)、行业含板块。"""
    db = SessionLocal()
    try:
        rows = []
        for i in range(12):
            rows.append(
                StrategyEvolution(
                    trade_date="2026-08-15", strategy_type="screener_breakout",
                    symbol=f"6001{i:02d}", ts_code=f"6001{i:02d}.SH", name=f"模拟{i}",
                    environment="测试", pct_3d=5.0, win_3d=1, hit_3d=1,
                    factors="{}", created_at="2026-08-15 16:00:00",
                )
            )
        # 超跌反弹周期=short（eval_field=pct_1d）；淘汰需样本≥20 → 24 条全亏
        for i in range(24):
            rows.append(
                StrategyEvolution(
                    trade_date="2026-08-15", strategy_type="screener_oversold_bounce",
                    symbol=f"6002{i:02d}", ts_code=f"6002{i:02d}.SH", name=f"模拟2{i}",
                    environment="测试", pct_1d=-2.0, pct_3d=-4.0, win_3d=0, hit_3d=0,
                    factors="{}", created_at="2026-08-15 16:00:00",
                )
            )
        for i in range(10):
            rows.append(
                StrategyEvolution(
                    trade_date="2026-08-15", strategy_type="industry",
                    symbol=f"6003{i:02d}", ts_code=f"6003{i:02d}.SH", name=f"模拟3{i}",
                    environment="测试", pct_3d=3.5, pct_5d=5.0, win_3d=1, hit_3d=1,
                    factors='{"industry": "半导体"}', created_at="2026-08-15 16:00:00",
                )
            )
        db.add_all(rows)
        db.commit()
    finally:
        db.close()


class TestStatus:
    def test_status_rules(self):
        assert _status_for(60.0, 50.0, 12) == ("强化", 1.3)
        assert _status_for(50.0, 30.0, 12) == ("稳定", 1.0)
        # 淘汰需样本≥20（防止单日极端行情误杀策略）；n=12 样本不足 → 观察
        assert _status_for(30.0, 10.0, 12) == ("观察", 0.8)
        assert _status_for(30.0, 10.0, 25) == ("淘汰", 0.3)
        assert _status_for(50.0, 30.0, 5) == ("观察", 0.8)  # 样本不足


class TestRound:
    def test_empty_graceful(self):
        """无样本/任意环境：优雅返回，不抛错（真实库已有回填数据时 records 非 0 也合法）。"""
        r = run_evolution_round()
        assert "error" not in r
        assert r["records"] >= 0

    def test_full_loop(self):
        """完整闭环：提炼终极策略 + 下发权重 + 记录轮次 + 返回机制。"""
        _seed_mock()
        r = run_evolution_round()
        assert r["round"] >= 1
        assert r["skills"] >= 3
        assert r["weight_changes"] >= 3

        dash = get_master_dashboard()
        assert len(dash["master_strategies"]) >= 3
        assert len(dash["skill_weights"]) >= 3
        assert len(dash["rounds"]) >= 1

        # 板块维度：行业精选应按半导体聚合。
        # 直接查表断言（dashboard 按样本数截断 top80，生产库样本充足时板块行可能被挤出展示，
        # 但聚合事实必须存在——周期匹配后 industry 用 5 日窗口，mock 已补 pct_5d；
        # 限定"测试"环境与生产数据隔离）。
        _db = SessionLocal()
        try:
            semi_rows = _db.execute(
                select(MasterStrategy).where(
                    MasterStrategy.board == "半导体",
                    MasterStrategy.environment == "测试",
                )
            ).scalars().all()
        finally:
            _db.close()
        assert len(semi_rows) >= 1
        assert semi_rows[0].status == "强化"

        # 返回机制：选股功能读取权重（"测试"环境与生产数据隔离）
        assert get_strategy_weight("测试", "screener_breakout") == 1.3
        assert get_strategy_weight("测试", "screener_oversold_bounce") == 0.3
        assert get_strategy_weight("测试", "not_exists") == 1.0

    def test_weight_persist_across_rounds(self):
        """权重跨轮保持：第二轮无变化时 updated_round 递增、权重不变。"""
        _seed_mock()
        run_evolution_round()
        db = SessionLocal()
        try:
            w = db.execute(
                select(StrategySkillWeight).where(
                    StrategySkillWeight.strategy_type == "screener_breakout",
                    StrategySkillWeight.environment == "测试",
                    # 板维度显式写死：本测试关心的是「该策略在本环境的汇总档」
                    # = L2 兜底行 board="全部"（min_samples=0，恒存在），
                    # 也正是 get_strategy_weight(env, stype) 默认读到的那一行。
                    # 不筛板会让判据随 StockBoard 表数据分布漂移（2026-09-18 DSH 裁「甲案」）。
                    StrategySkillWeight.board == "全部",
                )
            ).scalar_one_or_none()
            assert w is not None
            assert w.weight == 1.3
            r1 = w.updated_round
        finally:
            db.close()
        # 第二轮（同一批数据）
        run_evolution_round()
        db = SessionLocal()
        try:
            w = db.execute(
                select(StrategySkillWeight).where(
                    StrategySkillWeight.strategy_type == "screener_breakout",
                    StrategySkillWeight.environment == "测试",
                    StrategySkillWeight.board == "全部",  # 同上：本测试只认 L2 汇总档
                )
            ).scalar_one_or_none()
            assert w.updated_round == r1 + 1
            assert w.weight == 1.3
        finally:
            db.close()
