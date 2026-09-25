"""line_progress_v2 单测（进化仪表盘 v2 契约，2026-09-11 立）

改写依据：派单 `20260911-0238` 第四.1 条——DSH 原版测试引用的
`market_env_now` / `build_dashboard_payload` / `_metrics` 已被本合同结构
`{lines, env, env_matrix}` 取代（该结构已获 DSH 02:38 认可保留）。
本版按当前实现重写，保留 DSH 点名的四类断言：

  ① 结构完整（3 线 + env + env_matrix 3×4=12 格）+ 空样本不编造
  ② 成本口径单位一致性：er_net = er_gross − 0.2 个百分点
     （硬断言 `abs(er_gross - er_net - cost_pct) < 1e-9`，防 50× 量纲复现）
  ③ 环境分层聚合：按 trade_date join 权威四态，各态样本不串格
  ④ 样本 < min_samples → env-insufficient、数值 null（不编造）

隔离方式：内存 SQLite + monkeypatch `_env_series`（绕过 kline_daily 真实查询），
不碰生产库/测试库；真库命中由 DATABASE_URL 隔离兜底。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.evolution import StrategyEvolution
from app.services.line_progress_v2 import COST_PP, ROUNDS_PER_YEAR

# 契约字段（字段名不得改，逐项核对）
LINE_FIELDS = {
    "line", "label", "win_rate", "payoff", "er_gross", "er_net", "cost_impact",
    "turnover_annual", "annual_cost", "net_annual_return", "turnover_basis",
    "avg_ret", "insufficient", "active_today", "position_band", "targets", "status",
    # 成本后达标判定（单 0235：达标一律用成本后 E(R)，故 targets/status 各有 _net 版）
    "status_net", "targets_net",
    # `metric_source` 为口径来源标注（实现自 2026-09-11 起即有，本表原缺 ⇒ 陈旧红灯，
    # 2026-09-12 派单 20260912-0845 期间一并补齐，已取改动前原件取证）
    "metric_source",
}
ENV_FIELDS = {
    "current_state", "samples", "days_total", "position_band",
    "is_active_today", "alert", "alert_text", "as_of", "matrix_source",
    # 窗口覆盖自检（2026-09-12 派单 20260912-0845 新增，防"静默漏 join"）
    "window_start", "window_days", "unmatched_total", "coverage_ok", "coverage_note",
}
MATRIX_FIELDS = {"line", "env_state", "win_rate", "er", "samples", "status"}

# 固定环境序列：09-09 退潮 / 09-10 冰点（最后一日 = 当前态 = 冰点）
ENV_SERIES = [
    {"trade_date": "2026-09-09", "state": "退潮",
     "limit_up": 8, "adv_dec": 0.4, "p25": None, "p75": None, "window_n": 60},
    {"trade_date": "2026-09-10", "state": "冰点",
     "limit_up": 5, "adv_dec": 0.3, "p25": None, "p75": None, "window_n": 60},
]


@pytest.fixture()
def db_session(monkeypatch):
    """内存 SQLite 会话 + 固定环境序列，不碰真实库。"""
    monkeypatch.setattr(
        "app.services.line_progress_v2._env_series",
        lambda: [dict(r) for r in ENV_SERIES],
    )
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)  # 建已注册表（含 strategy_evolution）
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _add_picks(db, strategy_type, field, vals, trade_date="2026-09-10", environment="冰点"):
    """批量插入 strategy_evolution 记录。

    `trade_date` 必须与环境序列中的某日一致，否则 join 不命中（③ 的测点）；
    `field` 传 None 表示该字段未落库（测「不编造」用）。
    """
    for i, v in enumerate(vals):
        kwargs = {field: v} if field else {}
        db.add(StrategyEvolution(
            trade_date=trade_date, strategy_type=strategy_type,
            symbol=f"S{i:04d}", environment=environment,
            **kwargs,
        ))
    db.commit()


def test_structure_complete_on_empty_db(db_session):
    """① 空库 → lines 三条 + env + env_matrix 12 格，字段齐全、全落 insufficient。"""
    from app.services.line_progress_v2 import line_progress_v2

    out = line_progress_v2(db=db_session)
    # `sources`（口径来源标注）实现自 2026-09-11 起即有，本断言原缺该键 ⇒ 陈旧红灯，
    # 2026-09-12 派单 20260912-0845 期间一并补齐（非该派单引入，已取改动前原件取证）。
    assert set(out) == {"lines", "env", "env_matrix", "sources"}

    lines = out["lines"]
    assert {r["line"] for r in lines} == {"short", "mid", "long"}
    for r in lines:
        assert set(r) == LINE_FIELDS
        assert r["insufficient"] is True
        assert r["status"] == "insufficient"
        # 空样本不编造：数值一律 null，不是 0
        assert r["er_gross"] is None and r["er_net"] is None and r["cost_impact"] is None
        assert r["net_annual_return"] is None      # 依赖 er_net → 空样本必须 null，不编造 0
        # turnover_annual / annual_cost 是**口径常量**（与样本无关的假设），恒有值且随 basis 下发
        assert r["turnover_annual"] == pytest.approx(ROUNDS_PER_YEAR * 100)
        assert r["annual_cost"] == pytest.approx(ROUNDS_PER_YEAR * COST_PP)
        assert r["turnover_basis"]

    env = out["env"]
    assert set(env) == ENV_FIELDS
    assert env["current_state"] == "冰点"
    # 矩阵 12 格全不可用 → 走 FALLBACK_BAND 兜底（冰点=2~4，带格式不带「成」字，前端追加）；
    # ⚠️ 该兜底目前是「脱离方向的预设值」——是否应改为 gate_profile 成对配置见单 0235（due 9-11 18:00）
    assert env["position_band"] == "2~4"
    assert env["is_active_today"] is False
    assert isinstance(env["alert"], bool)

    matrix = out["env_matrix"]
    assert len(matrix) == 12
    for m in matrix:
        assert set(m) == MATRIX_FIELDS
        assert m["status"] == "env-insufficient"
        assert m["win_rate"] is None and m["er"] is None and m["samples"] == 0
    assert {(m["line"], m["env_state"]) for m in matrix} == {
        (ln, st) for ln in ("short", "mid", "long")
        for st in ("冰点", "退潮", "复苏", "高潮")
    }


def test_cost_is_charged_in_percentage_points(db_session):
    """② 成本按百分点扣：er_net = er_gross − 0.2pp（**不是** −0.004），单位一致。"""
    from app.services.line_progress_v2 import COST_PP, line_progress_v2

    # short 线的 morning 策略走 pct_1d；20 条样本（10 赚 1.0 / 10 亏 0.5）→ er_gross = 0.25
    _add_picks(db_session, "morning", "pct_1d", [1.0] * 10 + [-0.5] * 10)
    out = line_progress_v2(db=db_session)
    short = next(r for r in out["lines"] if r["line"] == "short")

    assert short["er_gross"] == pytest.approx(0.25)
    assert COST_PP == pytest.approx(0.2)                       # DEFAULT_COST=0.002（小数，双向）×100
    assert short["cost_impact"] == pytest.approx(-COST_PP)     # −0.2pp，不是 −0.004pp
    assert short["er_net"] == pytest.approx(short["er_gross"] - COST_PP)
    # 单位一致性硬断言（DSH 0238 点名）：差额恰等于成本本身，无 100× 量纲错
    assert abs(short["er_gross"] - short["er_net"] - COST_PP) < 1e-9
    assert short["status"] in ("pass", "fail")                 # 样本足够即非 insufficient
    # 成本后判定存在且自洽（单 0235：达标一律看成本后）
    assert short["status_net"] in ("pass", "fail")
    assert set(short["targets_net"]) >= {"er_target", "all_passed"}


def test_env_matrix_layers_by_trade_date(db_session):
    """③ 环境分层聚合：同一策略按交易日落到各自环境格，样本与数值不串格。"""
    from app.services.line_progress_v2 import line_progress_v2

    _add_picks(db_session, "morning", "pct_1d", [1.0] * 20, trade_date="2026-09-09")   # 退潮 → 全赚
    _add_picks(db_session, "morning", "pct_1d", [-1.0] * 20, trade_date="2026-09-10")  # 冰点 → 全亏
    out = line_progress_v2(db=db_session)

    def cell(state):
        return next(m for m in out["env_matrix"]
                    if m["line"] == "short" and m["env_state"] == state)

    ebb = cell("退潮")
    assert ebb["samples"] == 20 and ebb["status"] == "ok"
    assert ebb["win_rate"] == pytest.approx(100.0)
    assert ebb["er"] == pytest.approx(1.0)

    ice = cell("冰点")
    assert ice["samples"] == 20 and ice["status"] == "ok"
    assert ice["win_rate"] == pytest.approx(0.0)
    assert ice["er"] == pytest.approx(-1.0)

    # 未出现的环境态仍为 insufficient（不编造）
    assert cell("高潮")["status"] == "env-insufficient"


def test_env_matrix_insufficient_below_min(db_session):
    """④ 样本 < min_samples（默认 20）→ env-insufficient、数值 null。"""
    from app.services.line_progress_v2 import line_progress_v2

    _add_picks(db_session, "morning", "pct_1d", [1.0, -0.5, 2.0])  # 仅 3 条
    out = line_progress_v2(db=db_session)
    cell = next(m for m in out["env_matrix"]
                if m["line"] == "short" and m["env_state"] == "冰点")
    assert cell["samples"] == 3
    assert cell["status"] == "env-insufficient"
    assert cell["win_rate"] is None and cell["er"] is None


def test_missing_field_rows_are_not_fabricated(db_session):
    """④ 补充：eval_field 为 NULL 的行不计入样本（不把缺失当 0 收益编造）。"""
    from app.services.line_progress_v2 import line_progress_v2

    _add_picks(db_session, "morning", None, [None] * 25)  # trade_date 命中但 pct_1d 全空
    out = line_progress_v2(db=db_session)
    cell = next(m for m in out["env_matrix"]
                if m["line"] == "short" and m["env_state"] == "冰点")
    assert cell["samples"] == 0
    assert cell["status"] == "env-insufficient"
    assert cell["er"] is None


def test_gate_binds_to_direction_not_global_switch(db_session):
    """单 0235 口径：仓位带绑「正期望的线数」，非同环境一档（环境闸门非全局开关）。"""
    from app.services.line_progress_v2 import line_progress_v2

    # 仅 short 线的策略在冰点期为正 → 只有 short 可出手；env 仓位带按 1 条线 = 2~4
    _add_picks(db_session, "morning", "pct_1d", [1.0] * 20)
    out = line_progress_v2(db=db_session)
    short = next(r for r in out["lines"] if r["line"] == "short")
    assert short["active_today"] is True
    assert short["position_band"] == "2~4"          # 该线自己的额度
    assert out["env"]["position_band"] == "2~4"     # 1 条正期望线 → 全局带
    assert out["env"]["is_active_today"] is True
