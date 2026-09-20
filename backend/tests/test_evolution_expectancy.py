"""D8⑤ R-multiple 落库 + E(R) 期望值进化评估测试（2026-08-30）。"""
import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.evolution import EvolutionSkill, StrategyEvolution
from app.services.evolution_service import _risk_fields, refine_skills


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
        db.query(StrategyEvolution).filter(StrategyEvolution.trade_date == "2026-08-17").delete()
        db.query(EvolutionSkill).filter(EvolutionSkill.environment == "测试").delete()
        db.commit()
    finally:
        db.close()


def _seed(r_1d: float):
    db = SessionLocal()
    try:
        rows = []
        for i in range(12):
            rows.append(
                StrategyEvolution(
                    trade_date="2026-08-17", strategy_type="screener_breakout",
                    symbol=f"6001{i:02d}", ts_code=f"6001{i:02d}.SH", name=f"模R{i}",
                    environment="测试", pct_3d=5.0, pct_1d=3.0, win_3d=1, hit_3d=1,
                    entry_price=10.0, stop_price=9.0, risk_pct=10.0, r_1d=r_1d,
                    factors="{}", created_at="2026-08-17 16:00:00",
                )
            )
        db.add_all(rows)
        db.commit()
    finally:
        db.close()


def test_risk_fields():
    r = _risk_fields({"entry": [10.0, 10.1], "stop": 9.0})
    assert r["entry_price"] == 10.0 and r["stop_price"] == 9.0
    assert abs(r["risk_pct"] - 10.0) < 0.01
    # 止损高于入场 → 无效
    r2 = _risk_fields({"entry": [10.0, 10.1], "stop": 11.0})
    assert r2["risk_pct"] is None
    # 无字段 → 全 None
    r3 = _risk_fields({})
    assert r3 == {"entry_price": None, "stop_price": None, "risk_pct": None}


def test_negative_expectancy_downgrades():
    """高胜率但负期望（赢小亏大）→ 强制观察（胜率会骗人、期望R不会）。"""
    _seed(r_1d=-1.5)  # 全部 -1.5R：胜率 0 但 pct_3d 为正的对照…… 用 pct_3d>0 造"假高胜率"
    # 上面种子 pct_3d=5.0 → 3日胜率 100% 本该强化；r_1d 全负 → E(R)<0 强制观察
    refine_skills()
    db = SessionLocal()
    try:
        sk = db.execute(
            select(EvolutionSkill).where(
                EvolutionSkill.environment == "测试",
                EvolutionSkill.strategy_type == "screener_breakout",
                EvolutionSkill.skill_key == "all",
            )
        ).scalar_one_or_none()
        assert sk is not None
        assert sk.status == "观察", f"应被负期望降为观察，实际 {sk.status}"
        assert "E(R)=" in (sk.description or "")
        assert "负期望" in (sk.description or "")
    finally:
        db.close()


def test_positive_expectancy_keeps_strong():
    _seed(r_1d=2.0)  # 全赢 +2R：E(R)>0，100% 胜率 → 保持强化
    refine_skills()
    db = SessionLocal()
    try:
        sk = db.execute(
            select(EvolutionSkill).where(
                EvolutionSkill.environment == "测试",
                EvolutionSkill.strategy_type == "screener_breakout",
                EvolutionSkill.skill_key == "all",
            )
        ).scalar_one_or_none()
        assert sk is not None
        assert sk.status == "强化", f"正期望应保持强化，实际 {sk.status}"
    finally:
        db.close()
