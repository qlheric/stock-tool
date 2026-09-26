"""环境闸门执行器测试 —— 2026-09-11 P0 单配套。

覆盖三件本单必须成立的事：
  1. 判定表**绑定方向**（同一环境态在两个档案下结论相反）；
  2. 未知态/样本不足 → **保守放行**（不得误杀）；
  3. **影子模式不改选股结果**（这是"先影子后拦截"的底线），且落库幂等。

DB 由 conftest 改绑到测试库（`data/stock_tool_test.db`），本文件不碰生产库。
"""
from __future__ import annotations

import datetime as dt

import pytest


def test_evaluate_bound_to_direction():
    """闸门必须绑定「方向 × 态」：同一态在两档案下结论相反。"""
    from app.services.regime_gate import evaluate

    assert evaluate("冰点", "lowturn")["blocked"] is True
    assert evaluate("冰点", "momentum")["blocked"] is False, "追涨型冰点是最优环境，不得拦"
    assert evaluate("高潮", "momentum")["blocked"] is True
    assert evaluate("高潮", "lowturn")["blocked"] is False
    assert evaluate("复苏", "lowturn")["blocked"] is False


def test_evaluate_unknown_state_passes():
    """样本不足/取数失败 → 保守放行，且 state 归 None。"""
    from app.services.regime_gate import evaluate

    for v in (None, ""):
        r = evaluate(v)
        assert r["blocked"] is False
        assert r["state"] is None
        assert "未知" in r["reason"]


def test_profile_direction_conflict_detects_mismatch():
    """方向-档案错配自检能真的失败（不是恒返回 None）。"""
    from app.services import regime_gate as rg
    from app.services import three_piece_config as cfg

    assert rg.profile_direction_conflict() is None, "当前 momentum 档 + 方向过滤关 = 一致"

    orig_p, orig_a = cfg.GATE_PROFILE, cfg.DIR_FILTER_ACTIVE
    try:
        cfg.GATE_PROFILE = "lowturn"          # 方向仍是追涨，档案换成低量能档 → 必报错配
        rg.GATE_PROFILE = "lowturn"           # regime_gate 顶部 import 的是值拷贝，同步
        msg = rg.profile_direction_conflict()
        assert msg and "冰点" in msg
    finally:
        cfg.GATE_PROFILE, cfg.DIR_FILTER_ACTIVE = orig_p, orig_a
        rg.GATE_PROFILE = orig_p


def test_full_sample_flip_check_has_failure_power():
    """反前视自检必须能在构造样本上报出非零翻转（否则该检验无失败能力）。"""
    from app.services.regime_gate import full_sample_flip_check
    from app.services.regime_service import DailyMarketStat

    stats = [DailyMarketStat(trade_date=f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}",
                             limit_up=(40 if i < 60 else 100), adv=2000, dec=1000)
             for i in range(120)]
    chk = full_sample_flip_check(stats)
    assert chk["n"] == 61
    assert chk["n_flip"] > 0, "全样本 vs 滚动在构造样本下必然翻转"


def test_full_sample_flip_check_carries_domain_label():
    """S1（`20260926-1230`）：`flip_pct` 随样本域变 ⇒ 返回值必须自带域三件。

    红点（派单判据 1）：把 `regime_gate.full_sample_flip_check` 里
    `rate_label` 那一行改回裸值（如 `'%.2f%%' % chk_pct`），本测试必须**红在**
    `assert LABEL_RE.fullmatch(chk["rate_label"])` 上。
    """
    from app.services.rate_label import LABEL_RE
    from app.services.regime_gate import full_sample_flip_check
    from app.services.regime_service import DailyMarketStat

    stats = [DailyMarketStat(trade_date=f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}",
                             limit_up=(40 if i < 60 else 100), adv=2000, dec=1000)
             for i in range(120)]
    chk = full_sample_flip_check(stats, domain="测试构造样本",
                                 how="limit_up 前 60 日=40／后 60 日=100")

    # ① 域三件齐（域名 / 域定义「怎么切」/ 样本量）
    assert chk["domain"]["name"] == "测试构造样本"
    assert chk["domain"]["how"] == "limit_up 前 60 日=40／后 60 日=100", "how 由调用方给时不得被覆盖"
    assert chk["domain"]["n"] == chk["n"] == 61, "域里的 n 必须与顶层 n 同源"
    # ② 标签形态仍是 `1957` 那套（复用，非第二套）
    assert LABEL_RE.fullmatch(chk["rate_label"]), f"标签形态不符：{chk['rate_label']!r}"
    assert chk["rate_label"] == "@[域=测试构造样本|定义=limit_up 前 60 日=40／后 60 日=100|n=61]"
    # ③ 数值不变量（判据 2）：带域 / 不带域，`flip_pct` 逐字节一致（只加标签不动算法）
    assert chk["flip_pct"] == full_sample_flip_check(stats)["flip_pct"]
    # ④ 缺省 how 必须写清「怎么切」（含 window/min_periods/样本区间），不许只写名字
    d_how = full_sample_flip_check(stats)["domain"]["how"]
    assert "min_periods=60" in d_how and "window=250" in d_how and "120 日" in d_how
    assert "2024-01-01" in d_how and "2024-05-08" in d_how


def test_shadow_does_not_change_output_and_is_idempotent(_ensure_gate_table):
    """核心底线：影子模式下落库但**不改对外输出**，且同 key 幂等。"""
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.regime_gate_shadow import RegimeGateShadow
    from app.services.shadow_service import apply_direction_shadow

    strategy = f"pytest_gate_{dt.datetime.now().strftime('%H%M%S%f')}"
    items = [
        {"ts_code": "000001.SZ", "symbol": "000001", "name": "平安银行",
         "refine_score": 88.0, "score": 88.0},
        {"ts_code": "600000.SH", "symbol": "600000", "name": "浦发银行",
         "refine_score": 77.0, "score": 77.0},
    ]
    try:
        out = apply_direction_shadow(strategy, items, "refine_score")
        # ① 输出不变：影子只旁路观测，绝不能改主链结果
        assert [o["ts_code"] for o in out] == [i["ts_code"] for i in items]

        db = SessionLocal()
        try:
            rows = db.execute(
                select(RegimeGateShadow).where(RegimeGateShadow.strategy == strategy)
            ).scalars().all()
            assert len(rows) == 2, "两个候选都该落闸门影子表（含放行行，便于自洽统计）"
            assert {r.ts_code for r in rows} == {"000001.SZ", "600000.SH"}
            for r in rows:
                assert r.blocked in (0, 1)
                assert r.profile, "必须记下当时的档案名（事后换档案不影响审计）"
                assert r.direction
        finally:
            db.close()

        # ② 幂等：同 date+strategy+ts_code 再跑一次不应新增行
        apply_direction_shadow(strategy, items, "refine_score")
        db = SessionLocal()
        try:
            n = len(db.execute(
                select(RegimeGateShadow).where(RegimeGateShadow.strategy == strategy)
            ).scalars().all())
            assert n == 2, f"幂等被破坏，重复写入后行数 = {n}"
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            for r in db.execute(
                select(RegimeGateShadow).where(RegimeGateShadow.strategy == strategy)
            ).scalars().all():
                db.delete(r)
            db.commit()
        finally:
            db.close()


def test_blocked_verdict_reaches_db(_ensure_gate_table):
    """确定性验「拦得对」：显式传停手态，落库行必须 blocked=1 且带理由。

    不依赖"今天恰好是不是停手态"，否则这条测试会随行情飘。
    """
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.regime_gate_shadow import RegimeGateShadow
    from app.services.regime_gate import apply_gate_shadow

    strategy = f"pytest_blocked_{dt.datetime.now().strftime('%H%M%S%f')}"
    items = [{"ts_code": "000001.SZ", "symbol": "000001", "name": "平安银行", "score": 90.0}]
    try:
        v = apply_gate_shadow(strategy, items, "score", state="高潮")   # momentum 档的停手态
        assert v["blocked"] is True
        db = SessionLocal()
        try:
            r = db.execute(
                select(RegimeGateShadow).where(RegimeGateShadow.strategy == strategy)
            ).scalar_one()
            assert r.blocked == 1
            assert r.regime == "高潮"
            assert r.direction == "momentum"
            assert "停手态" in (r.reason or "")
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            for r in db.execute(
                select(RegimeGateShadow).where(RegimeGateShadow.strategy == strategy)
            ).scalars().all():
                db.delete(r)
            db.commit()
        finally:
            db.close()


@pytest.fixture
def _ensure_gate_table():
    """确保新表在测试库存在（新表不走既有迁移，走 create_all）。"""
    from app.core.database import engine
    from app.models.regime_gate_shadow import RegimeGateShadow

    RegimeGateShadow.__table__.create(bind=engine, checkfirst=True)
    yield
