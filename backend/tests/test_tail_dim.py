"""tail_dim 维度独立进化闭环测试（D6①，2026-08-29，仿 morning_dim）。

验证：tail 记录带 tail_dims → 分组 → 维度权重下发(strategy_type='tail_dim:xx')
→ 选股侧 get_strategy_weight 读取 → 整体层保持"独立/1.0"不整组淘汰。
"""
import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.evolution import StrategyEvolution
from app.models.master_strategy import MasterStrategy, StrategySkillWeight
from app.services.master_strategy_service import get_strategy_weight, run_evolution_round


@pytest.fixture(autouse=True)
def _cleanup(test_db_guard):
    yield
    db = SessionLocal()
    try:
        test_db_guard(db)  # 保险：非测试库直接拒绝删除（P0 2026-09-11）
        db.query(MasterStrategy).delete()
        db.query(StrategySkillWeight).delete()
        db.query(StrategyEvolution).filter(StrategyEvolution.trade_date == "2026-08-16").delete()
        db.commit()
    finally:
        db.close()


def _seed():
    """插入 tail 模拟回填数据（独立环境"测试"）：12 条命中"价值潜伏"维度，3 日全胜。"""
    db = SessionLocal()
    try:
        rows = []
        for i in range(12):
            rows.append(
                StrategyEvolution(
                    trade_date="2026-08-16", strategy_type="tail",
                    symbol=f"6004{i:02d}", ts_code=f"6004{i:02d}.SH", name=f"尾模{i}",
                    environment="测试", pct_3d=4.0, win_3d=1, hit_3d=1,
                    factors='{"tail_dims": {"价值潜伏": 1}}', created_at="2026-08-16 15:00:00",
                )
            )
        db.add_all(rows)
        db.commit()
    finally:
        db.close()


def test_tail_dim_loop():
    _seed()
    r = run_evolution_round()
    assert "error" not in r, r

    db = SessionLocal()
    try:
        # 1. 维度权重下发：strategy_type='tail_dim:价值潜伏'，board='全部'
        dim_w = db.execute(
            select(StrategySkillWeight).where(
                StrategySkillWeight.strategy_type == "tail_dim:价值潜伏",
                StrategySkillWeight.environment == "测试",
            )
        ).scalars().all()
        assert len(dim_w) >= 1
        assert dim_w[0].board == "全部"
        assert dim_w[0].status == "强化"  # 12 样本 3 日全胜+全达标

        # 2. 整体层：tail 保持"独立/1.0"（独立功能不整组淘汰）
        overall = db.execute(
            select(StrategySkillWeight).where(
                StrategySkillWeight.strategy_type == "tail",
                StrategySkillWeight.board == "全部",
                StrategySkillWeight.environment == "测试",
            )
        ).scalar_one_or_none()
        assert overall is not None
        assert overall.status == "独立"
        assert overall.weight == 1.0

        # 3. master_strategy 维度行（board='tail_dim:价值潜伏'，stype='tail'）
        m_rows = db.execute(
            select(MasterStrategy).where(
                MasterStrategy.board == "tail_dim:价值潜伏",
                MasterStrategy.environment == "测试",
            )
        ).scalars().all()
        assert len(m_rows) >= 1
    finally:
        db.close()

    # 4. 选股侧读取：维度权重强化 1.3；无该维度时回退 1.0
    assert get_strategy_weight("测试", "tail_dim:价值潜伏") == 1.3
    assert get_strategy_weight("测试", "tail_dim:不存在维度") == 1.0
    assert get_strategy_weight("测试", "tail") == 1.0  # 独立功能整体层恒中性
