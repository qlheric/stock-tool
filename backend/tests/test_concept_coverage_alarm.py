"""概念数据「部分缺失」显式告警（DSH 派单 `20260925-2240` §三.3）。

立据（09-24 实况）：`concept_board` 387 → 175、`concept_daily` 375 → 35，
而全链只有一行 WARNING、消费面照旧出数 ⇒ **用户看到的是错数**。
本测试要证三件事：**能红**（阳性）· **不乱红**（阴性）· **判据改坏后必须不红**（对照）。

判据改坏那一条是 `v1.8.6⑤`「无产物不算命中」的同族要求：只证「能红」不证「会因判据而红」，
等于没验 —— 阈值调成 0 仍报警，说明红的是别的东西。
"""
import datetime as dt

import pytest


@pytest.fixture(autouse=True)
def _no_sina_fallback(monkeypatch):
    """2026-12-22：新增新浪备用源后，本文件用例默认把新浪源打桩为空，保持既定「东财路径」测试语义。"""
    import app.services.concept_adapter as ca

    monkeypatch.setattr(ca, "fetch_concept_members_sina", lambda name: [])
from sqlalchemy import delete, select

from app.models.concept import ConceptBoard, ConceptMember
from app.services.concept_service import (
    COVERAGE_ABS_FLOOR_BOARD,
    COVERAGE_ABS_FLOOR_DAILY,
    COVERAGE_MIN_RATIO,
    coverage_alarm,
    coverage_check_applicable,
    warn_if_undercovered,
)

# 用**远期**日期造输入：`_prev_day_coverage` 取的是 `max(trade_date) < today`，
# 若用 1990 这类过去日期，测试库里的真实数据会盖过它 ⇒ 必须取比真实数据更晚的日期。
D_PREV = "2099-01-02"
D_TODAY = "2099-01-03"


@pytest.fixture(autouse=True)
def _no_push(monkeypatch):
    """告警会调 `_notify_agent` 推 PushPlus —— 测试一律拦成空操作（禁真推送）。"""
    import app.collectors.jobs as jobs

    monkeypatch.setattr(jobs, "_notify_agent", lambda title, content: None)


def _seed(db, date: str, n: int, source: str) -> None:
    db.execute(delete(ConceptBoard).where(ConceptBoard.trade_date == date))
    for i in range(n):
        db.add(ConceptBoard(
            concept_code="ZZ%04d" % i, concept_name="测试板块%d" % i, trade_date=date,
            pct_chg=0.0, lead_stock="", up_count=None, down_count=None,
            total_mv=None, main_inflow=None, source=source,
            created_at=dt.datetime(2099, 1, 1).strftime("%Y-%m-%d %H:%M:%S"),
        ))
    db.commit()


def _cleanup(db) -> None:
    db.execute(delete(ConceptBoard).where(ConceptBoard.trade_date.in_([D_PREV, D_TODAY])))
    db.commit()


# ---------- 甲 纯判据 ----------

def test_positive_504_to_175_must_alarm():
    """阳性：前日 504、当日 175（= 09-24 实况）⇒ 必须报警。"""
    msg = coverage_alarm(504, 175)
    assert msg is not None, "504→175 未报警 = 判据失效"
    assert "175" in msg and "504" in msg and "34.7%" in msg   # 175/504 = 34.7%（不是缺口的 65.3%）


def test_negative_full_coverage_silent():
    """阴性：覆盖不变 ⇒ 不许报警（防「恒真判据」）。"""
    assert coverage_alarm(504, 504) is None
    assert coverage_alarm(375, 375) is None
    assert coverage_alarm(387, 386) is None      # 09-22/23 那种同源 ±1 抖动


def test_boundary_exactly_at_ratio_is_silent():
    """边界：恰好等于 `prev × ratio` 不算越线（判据用严格 `<`）。"""
    assert coverage_alarm(500, 450, ratio=0.9) is None
    assert coverage_alarm(500, 449, ratio=0.9) is not None


def test_no_baseline_never_alarms():
    """无基线（库空/首次采集）**不出判** —— 无基线时报警恒为假红。"""
    assert coverage_alarm(0, 0) is None
    assert coverage_alarm(0, 100) is None


def test_broken_criterion_must_not_alarm():
    """阴性对照：把判据改坏（阈值 0）⇒ 同一 504→175 输入必须**不报**。

    这一条证明上面那条阳性红的是「判据」，不是别的巧合。
    """
    assert coverage_alarm(504, 175, ratio=0.0) is None


# ---------- 乙 端到端（真实库上造输入） ----------

def test_e2e_alarm_fires_on_seeded_gap(caplog):
    """端到端：库内造「前日 504 / 当日 175」⇒ ERROR 落日志 ＋ 返回告警文本。"""
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        _seed(db, D_PREV, 504, "em")
        _seed(db, D_TODAY, 175, "sina")
        with caplog.at_level("ERROR", logger="concept_service"):
            msg = warn_if_undercovered(db, ConceptBoard, D_TODAY, 175, "sina")
        assert msg is not None, "库内 504→175 未报警"
        errs = [r for r in caplog.records if r.levelname == "ERROR"]
        assert errs, "未打 ERROR（DSH 明确要求不是一行 WARNING）"
        text = errs[0].getMessage()
        assert "覆盖不足" in text and "源已切换" in text, text
    finally:
        _cleanup(db)
        db.close()


def test_e2e_silent_when_coverage_matches():
    """端到端阴性：前日 504 / 当日 504 ⇒ 不报警。"""
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        _seed(db, D_PREV, 504, "em")
        _seed(db, D_TODAY, 504, "em")
        assert warn_if_undercovered(db, ConceptBoard, D_TODAY, 504, "em") is None
    finally:
        _cleanup(db)
        db.close()


def test_threshold_is_the_documented_one():
    """阈值本身也锁一下：DSH §三.3 定的是 0.9，被改动必须红。"""
    assert COVERAGE_MIN_RATIO == 0.9


# ---------- 丙 非交易日门（本轮自曝后补） ----------

def test_non_trading_day_must_not_alarm():
    """非交易日不出判：当日 0 行是**预期**，不是缺失。

    09-25 实况：`update_market_struct` 是**每日** 16:20 触发（没有 `is_trade_day` 门），
    判据直接跑 ⇒ `0 < 375 × 0.9` 命中 ⇒ **误报并真推了一次 PushPlus**。
    """
    assert coverage_check_applicable("2026-09-25") is False   # 已确认的非交易日
    assert coverage_check_applicable("2026-09-24") is True    # 已确认的交易日
    # 与判据合看才是完整语义：非交易日的 0 覆盖**不该**走告警分支
    assert coverage_alarm(375, 0) is not None, "判据本身该红（交易日 0 覆盖确属缺失）"


# ---------- 丁 绝对下限（派单 `20260925-2300` §一.3） ----------

def test_abs_floor_fires_where_ratio_cannot():
    """下限的要害：**与基线无关** ⇒ 基线自己已经很低时，比值线放行、下限线仍红。

    09-24 实况：`concept_board` 175 一旦成为基线，比值线 = 157.5 ⇒ 降到 160 也**不报**，
    缺口就此永久静默 —— 这正是 §一.3 立据的那条陷阱。
    """
    assert coverage_alarm(175, 160, ratio=0.9) is None, "比值线在低基线下确实放行"
    assert coverage_alarm(175, 160, floor=200) is not None, "下限线必须独立生效"


def test_abs_floor_fires_without_baseline():
    """`prev_n <= 0`（库空/首采）时比值判据必不出判，下限仍须生效。"""
    assert coverage_alarm(0, 150) is None
    assert coverage_alarm(0, 150, floor=200) is not None


def test_abs_floor_boundary_and_negative():
    """边界：恰好等于下限不算越线（严格 `<`）；远超下限不许红。

    ⚠ 隔离写法：边界用例必须把**比值线**关掉（`ratio=0.0`），否则红的是比值不是下限
    —— 首版测试就栽在这（`coverage_alarm(504, 200, floor=200)` 被比值线判红），
    属「能红对照必须一次只动一个变量」同族（`v1.8.72③`）。
    """
    assert coverage_alarm(504, 200, ratio=0.0, floor=200) is None
    assert coverage_alarm(504, 199, ratio=0.0, floor=200) is not None
    assert coverage_alarm(504, 504, ratio=0.0, floor=200) is None
    assert coverage_alarm(375, 375, ratio=0.0, floor=300) is None
    # 两条线并存：这个输入比值线就该红（下限线此时不越线）
    assert coverage_alarm(504, 200, floor=200) is not None


def test_abs_floor_broken_must_not_alarm():
    """能红对照：把下限关掉（`floor=0`）⇒ 同一输入必须**不报**。

    只证「能红」不证「因这条判据而红」，阈值调成 0 仍报警就说明红的是别的东西。
    """
    assert coverage_alarm(175, 160, floor=0) is None


def test_floor_constants_are_locked():
    """阈值本身也锁：按源定阈（板块历史 386–504 取 **300** · 日线稳定 375 取 300）。

    ⚠ 2026-09-29 修订：板块下限由 **200 → 300**（原「≈ 半量」对 386 起的源过松 ——
    200–299 的半量缺口日既不该静默、也是写入窗口补跑该抓的；且与日线同为 300，
    消除两表阈值分叉）。立据见 `concept_service.COVERAGE_ABS_FLOOR_BOARD` 处注释。
    **这条测试同步改值**：常量被再改动仍必须红。
    """
    assert COVERAGE_ABS_FLOOR_BOARD == 300
    assert COVERAGE_ABS_FLOOR_DAILY == 300


# ---------- 戊 码空间桥 ＋ 停摆告警（派单 `20260925-2300` §一.1/§一.2） ----------

D_MEMBER = "2099-02-03"


def _board(code: str, name: str, source: str = "ths") -> dict:
    return {"concept_code": code, "concept_name": name, "pct_chg": 0.0,
            "lead_stock": "", "up_down": "", "total_mv": None, "source": source}


def _cleanup_members(db) -> None:
    db.execute(delete(ConceptMember).where(ConceptMember.trade_date == D_MEMBER))
    db.commit()


def test_is_em_bk_code_shape():
    """码形状判据：同花顺/新浪合成码**不是**东财码 —— 连「加 BK 前缀」也救不了。"""
    from app.services.concept_adapter import is_em_bk_code

    assert is_em_bk_code("BK0816") and is_em_bk_code("BK1051")
    assert not is_em_bk_code("T810bb79e")
    assert not is_em_bk_code("BKT810bb79e"), "加 BK 前缀仍是非法码（实测同样 0 行）"
    assert not is_em_bk_code("") and not is_em_bk_code(None)


def test_members_resolved_by_name_bridge(monkeypatch):
    """T 码板块经「名称 → BK 码」桥解析后**能入库**，且**两表可 join** —— 修法核心断言。

    入库码＝**东财 BK 码**（2026-09-29 写入端只落 `bk`）：`/concept/boards` 与 `/concept/members`
    必须同码空间才能 join。同花顺源合成码（`T`+md5）**只**用于列表标识、**不入库**；`concept_board`
    尚有 652 行历史 T 码桥解不出，那些板块在 `/concept/members` 仍为 0 行，属**已知残留**。
    """
    import app.services.concept_service as cs
    from app.core.database import SessionLocal

    seen_fetch: list[str] = []
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: [_board("T810bb79e", "华为汽车")])
    monkeypatch.setattr(cs, "fetch_em_board_code_map", lambda: {"华为汽车": "BK1029"})

    def _fake_members(bk):
        seen_fetch.append(bk)
        return [{"symbol": "600418", "name": "江淮汽车", "pct_chg": 1.0}]

    monkeypatch.setattr(cs, "fetch_concept_members", _fake_members)

    db = SessionLocal()
    try:
        _cleanup_members(db)
        res = cs.update_concept_members(trade_date=D_MEMBER)
        assert res["members"] == 1, "桥解析后仍 0 成员 = 停摆未修好"
        assert res["unresolvable"] == 0
        stored = db.execute(
            select(ConceptMember.concept_code).where(ConceptMember.trade_date == D_MEMBER)
        ).scalars().all()
        # 2026-09-29 DSH 裁定：入库码＝东财 BK 码（写入端已改；原断言记录的是旧口径）
        assert list(stored) == ["BK1029"], \
            "入库码必须是东财 BK 码（与 /concept/boards 同码空间），否则 join 不上、/concept/members 永远 0 行"
        assert seen_fetch == ["BK1029"], "拉取必须走 BK 码（成分股接口只认它）"
    finally:
        _cleanup_members(db)
        db.close()


def test_members_stall_alarms_when_bridge_unavailable(monkeypatch, caplog):
    """形态乙（本次事故真身）：源桥不可用 ⇒ 全量码映射不到 ⇒ **必须 ERROR**，不许静默。"""
    import app.services.concept_service as cs
    from app.core.database import SessionLocal

    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: [_board("T810bb79e", "华为汽车")])
    monkeypatch.setattr(cs, "fetch_em_board_code_map", lambda: {})   # 东财被风控
    db = SessionLocal()
    try:
        _cleanup_members(db)
        with caplog.at_level("ERROR"):
            res = cs.update_concept_members(trade_date=D_MEMBER)
    finally:
        db.close()
    assert res["members"] == 0 and res["unresolvable"] == 1
    assert any(r.levelname == "ERROR" and "停摆" in r.getMessage() for r in caplog.records), \
        "全量码不可解析却无 ERROR = 又回到静默停摆"


def test_members_stall_alarms_on_zero_hit(monkeypatch, caplog):
    """形态甲：码可解析、但接口拉回 0 成员 ⇒ **必须 ERROR**。"""
    import app.services.concept_service as cs
    from app.core.database import SessionLocal

    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: [_board("T810bb79e", "华为汽车")])
    monkeypatch.setattr(cs, "fetch_em_board_code_map", lambda: {"华为汽车": "BK1029"})
    monkeypatch.setattr(cs, "fetch_concept_members", lambda bk: [])
    # 2026-12-22：东财成分股为 0 时会走新浪备用源 ⇒ 本用例测「零命中告警」，备用源也必须打桩为空
    import app.services.concept_adapter as ca

    monkeypatch.setattr(ca, "fetch_concept_members_sina", lambda name: [])
    db = SessionLocal()
    try:
        _cleanup_members(db)
        with caplog.at_level("ERROR"):
            res = cs.update_concept_members(trade_date=D_MEMBER)
    finally:
        db.close()
    assert res["members"] == 0
    assert any(r.levelname == "ERROR" and "停摆" in r.getMessage() for r in caplog.records)


def test_members_negative_control_no_alarm(monkeypatch, caplog):
    """阴性对照：正常采到成员 ⇒ **不许** ERROR（防「恒真告警」）。"""
    import app.services.concept_service as cs
    from app.core.database import SessionLocal

    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: [_board("T810bb79e", "华为汽车")])
    monkeypatch.setattr(cs, "fetch_em_board_code_map", lambda: {"华为汽车": "BK1029"})
    monkeypatch.setattr(cs, "fetch_concept_members",
                        lambda bk: [{"symbol": "600418", "name": "江淮汽车", "pct_chg": 1.0}])
    db = SessionLocal()
    try:
        _cleanup_members(db)
        with caplog.at_level("ERROR"):
            res = cs.update_concept_members(trade_date=D_MEMBER)
        assert res["members"] == 1
        assert not [r for r in caplog.records
                    if r.levelname == "ERROR" and "停摆" in r.getMessage()]
    finally:
        _cleanup_members(db)
        db.close()
