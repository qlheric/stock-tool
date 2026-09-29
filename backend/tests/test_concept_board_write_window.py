# -*- coding: utf-8 -*-
"""`concept_board` **写入窗口韧性**（补跑 ＋ 覆盖度告警）· 可红判据（2026-09-29）。

背景（本单背景，不在此重复调查）：`concept_board` 的唯一写盘路径 = `update_concept_boards()`
← `run_concept_refresh()` ← `job_daily_check`（`scheduler.py` `CronTrigger(hour=21, minute=0)`），
而 `job_concept_refresh` **未注册进 scheduler** ⇒ 21:00 那一次失败/写不完整，**当天没有第二个窗口**
（历史写盘时刻均为 21:00:0x；09-21 有「交易日整天 0 行」先例）。本文件证三件事：

① **补跑窗口**：21:00 写入 0 行 ⇒ 补跑被触发**且最终行数达标**；**阴性对照**（写满 387）⇒ **不补跑**。
② **覆盖度告警**：不足 ⇒ `ERROR`（写明「当日 board 行数 N < 阈值 F」）＋ `_notify_agent` 被调用；
   **阴性对照**（达标）⇒ 无 ERROR、无通知。
③ **幂等**：同一天补跑两次（两次都真写）⇒ 行数不变、重复组 0。

纪律：**绝不在生产库上跑**（`tests/conftest.py` 保险丝：库文件名必须含 `test`）。时间用**注入**：
把 `concept_service.dt` 换成「假今天」的 shim，使 `update_concept_boards()` 内部 `dt.date.today()`
与本文件的目标日**对齐同一交易日**（否则测出来的是两天的差）。
"""
import datetime as dt

import pytest
from sqlalchemy import delete, select

import app.services.concept_service as cs
from app.core.database import SessionLocal
from app.models.concept import ConceptBoard

FAKE_TODAY = "2099-01-04"      # 假今天（库内无任何真实数据，绝不与生产日期冲突）
FLOOR = cs.COVERAGE_ABS_FLOOR_BOARD


# ---------- 夹具：时间注入 ＋ 交易日门 ＋ 推送间谍 ----------

class _FakeDate(dt.date):
    @classmethod
    def today(cls):
        return cls(2099, 1, 4)


class _FakeDT:                      # 只覆盖「今天」；其余时间语义照旧
    date = _FakeDate
    datetime = dt.datetime
    timedelta = dt.timedelta


@pytest.fixture(autouse=True)
def _inject(monkeypatch):
    """注入假今天 ＋ 把交易日门固定为 True（**不去打网络日历**）＋ 推送拦成间谍。"""
    import app.collectors.jobs as jobs
    import app.utils.trade_calendar as tc

    monkeypatch.setattr(cs, "dt", _FakeDT)
    monkeypatch.setattr(tc, "is_trade_day", lambda d=None: True)

    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(jobs, "_notify_agent", lambda title, content: sent.append((title, content)))
    yield sent


@pytest.fixture(autouse=True)
def _clean():
    """每个用例前后清掉本文件用的假日期的行 ＋ 补跑台账（台账落在测试库旁边）。"""
    def _wipe():
        db = SessionLocal()
        try:
            db.execute(delete(ConceptBoard).where(ConceptBoard.trade_date == FAKE_TODAY))
            db.commit()
        finally:
            db.close()
        cs._catchup_state_path().unlink(missing_ok=True)

    _wipe()
    yield
    _wipe()


def _seed(n: int, source: str = "em", t_n: int = 0) -> None:
    """造当日行：`n` 行 **BK 码** ＋ `t_n` 行**非 BK（T 码等）**。

    `t_n` 是 2026-09-29 本单新增：库内**存量** T 行（`T`+md5，同花顺合成码）不删不改，
    但**不许**再顶「达标」⇒ 判据口径专项用例（见文件末「丁 判据口径」段）。
    """
    db = SessionLocal()
    try:
        db.execute(delete(ConceptBoard).where(ConceptBoard.trade_date == FAKE_TODAY))
        for i in range(n):
            db.add(ConceptBoard(
                concept_code="BK%04d" % (1000 + i), concept_name="测试板块%d" % i,
                trade_date=FAKE_TODAY, pct_chg=0.0, lead_stock="", up_count=None,
                down_count=None, total_mv=None, main_inflow=None, source=source,
                created_at=dt.datetime(2099, 1, 1).strftime("%Y-%m-%d %H:%M:%S"),
            ))
        for i in range(t_n):
            db.add(ConceptBoard(
                concept_code="T%08x" % i, concept_name="T码存量板块%d" % i,
                trade_date=FAKE_TODAY, pct_chg=0.0, lead_stock="", up_count=None,
                down_count=None, total_mv=None, main_inflow=None, source="ths",
                created_at=dt.datetime(2099, 1, 1).strftime("%Y-%m-%d %H:%M:%S"),
            ))
        db.commit()
    finally:
        db.close()


def _count() -> int:
    db = SessionLocal()
    try:
        return cs.board_coverage_count(db, FAKE_TODAY)
    finally:
        db.close()


def _total_count() -> int:
    """当日**总行数**（含 T 码）—— `board_coverage_count` 的对照读数，只进文案/对照。"""
    db = SessionLocal()
    try:
        return cs.board_total_count(db, FAKE_TODAY)
    finally:
        db.close()


def _dups() -> int:
    db = SessionLocal()
    try:
        return cs.board_duplicate_groups(db, FAKE_TODAY)
    finally:
        db.close()


def _fake_source(n: int):
    """假板块列表源（模拟 21:00 那次写盘会写进去的东西）。"""
    return [{"concept_code": "BK%04d" % (1000 + i), "concept_name": "测试板块%d" % i,
             "pct_chg": 0.0, "lead_stock": "", "total_mv": None, "source": "em"}
            for i in range(n)]


def _spy_writer(monkeypatch):
    """给真写盘套一层计数器（**走的仍是真 `update_concept_boards`**，不是打桩）。"""
    calls: list[int] = []
    real = cs.update_concept_boards

    def _spy():
        calls.append(1)
        return real()

    monkeypatch.setattr(cs, "update_concept_boards", _spy)
    return calls


# ---------- 甲 补跑窗口 ----------

def test_positive_zero_rows_triggers_catchup_and_reaches_floor(monkeypatch):
    """阳性：造「21:00 写入 0 行」⇒ 断言补跑被触发 **且最终行数达标**。"""
    _seed(0)
    assert _count() == 0, "前置：目标日必须从 0 行起（否则测的不是补跑）"
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(350))
    calls = _spy_writer(monkeypatch)

    res = cs.run_board_catchup(today=FAKE_TODAY)

    assert res["action"] == "ran", "0 行却没触发补跑 = 窗口韧性未生效"
    assert len(calls) == 1, "补跑必须真调一次写盘（不是只写日志）"
    assert res["n_after"] >= FLOOR, "补跑后仍不足（%s < %s）= 没达标" % (res["n_after"], FLOOR)
    assert _count() == 350


def test_negative_full_coverage_must_not_catchup(monkeypatch):
    """阴性对照：写满 387（健康日实况）⇒ **不许补跑**（防「恒跑」）。"""
    _seed(387)
    assert _count() == 387
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(0))
    calls = _spy_writer(monkeypatch)

    res = cs.run_board_catchup(today=FAKE_TODAY)

    assert res["action"] == "skip" and res["reason"] == "达标", res
    assert len(calls) == 0, "387 行（> 阈值 %d）却补跑了 = 判据恒真" % FLOOR
    assert _count() == 387, "阴性对照下不许动库"


def test_criterion_broken_must_not_run():
    """能红对照：把判据改坏（阈值 0 ⇒ `0 >= 0` 恒达标）⇒ 同一「0 行」输入必须**判定不跑**。

    这一条证明上面阳性红的是「判据」，不是别的巧合（`v1.8.6⑤` 同族要求）。
    """
    assert cs.board_catchup_decision(0, 0, 0) == (False, "达标")
    assert cs.board_catchup_decision(0, FLOOR, 0) == (True, "不足")


def test_attempt_limit_is_enforced(monkeypatch):
    """「最多 N 次」：次数用满 ⇒ 即使仍不足也不再跑（防两窗之后无限重跑）。"""
    _seed(0)
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(10))
    calls = _spy_writer(monkeypatch)

    assert cs.run_board_catchup(today=FAKE_TODAY)["attempt"] == 1
    assert cs.run_board_catchup(today=FAKE_TODAY)["attempt"] == 2
    res = cs.run_board_catchup(today=FAKE_TODAY)

    assert res["action"] == "skip" and res["reason"] == "已达上限", res
    assert len(calls) == cs.BOARD_CATCHUP_MAX_ATTEMPTS == 2


def test_scheduler_registers_2130_and_2200_windows():
    """结构判据：两个窗口必须真挂在 scheduler 上（21:30 / 22:00），否则判据永不被触发。"""
    from app.collectors.scheduler import build_scheduler

    sched = build_scheduler()
    jobs = {j.id: j for j in sched.get_jobs()}
    for jid in ("concept_board_catchup_2130", "concept_board_catchup_2200"):
        assert jid in jobs, "缺 job %s ⇒ 补跑窗口根本没被调度（21:00 失败就整天 0 行）" % jid
    # 断言到 cron 字段级（`str(trigger)` = `cron[hour='21', minute='30']`）：
    # 时间被改动必须红，否则"窗口挂上了、但挂在别的时刻"会静默通过。
    assert "hour='21'" in str(jobs["concept_board_catchup_2130"].trigger)
    assert "minute='30'" in str(jobs["concept_board_catchup_2130"].trigger)
    assert "hour='22'" in str(jobs["concept_board_catchup_2200"].trigger)
    assert "minute='0'" in str(jobs["concept_board_catchup_2200"].trigger)


# ---------- 乙 覆盖度告警 ----------

def test_insufficient_logs_error_with_literal_text_and_notifies(monkeypatch, caplog, _inject):
    """阳性：不足 ⇒ `ERROR` 写明「BK 码行数 N < 阈值 F」＋ 并列总行数 ＋ `_notify_agent` 被调用。

    ⚠ 2026-09-29 DSH 裁定（判据改数 BK 空间）后**同步改断言**：旧断言锁的是
    `当日 board 行数 0 < 阈值 300`（当时口径 = 总行数、只一个数）；现口径 = BK 行数，
    且本单要求**同时给两个数**（BK 行数 / 总行数）以便分辨「T 掩护」⇒ 断言随之改为
    「BK 码行数 N < 阈值 F」＋「当日总行数 M 行」两句都在。常量 `FLOOR` 不变（仍 300）。
    """
    _seed(0)
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(350))

    with caplog.at_level("ERROR", logger="concept_service"):
        cs.run_board_catchup(today=FAKE_TODAY)

    errs = [r.getMessage() for r in caplog.records
            if r.levelname == "ERROR" and "写入窗口覆盖不足" in r.getMessage()]
    assert errs, "覆盖不足却无 ERROR（本单明确要求不是一行 WARNING）"
    assert "当日 BK 码行数 0 < 阈值 %d" % FLOOR in errs[0], errs[0]
    assert "当日总行数 0 行" in errs[0], "判据只数 BK 空间 ⇒ 文案必须并列给出总行数：%s" % errs[0]
    assert _inject, "覆盖不足却未调用 _notify_agent（推送面看不见 = 白修）"
    assert any("覆盖" in t for t, _c in _inject), _inject


def test_negative_sufficient_no_error_no_notify(monkeypatch, caplog, _inject):
    """阴性对照：达标（387 ≥ 阈值）⇒ **无**「覆盖不足」ERROR、**无**通知。"""
    _seed(387)
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(0))

    with caplog.at_level("ERROR", logger="concept_service"):
        cs.run_board_catchup(today=FAKE_TODAY)

    assert not [r for r in caplog.records
                if r.levelname == "ERROR" and "写入窗口覆盖不足" in r.getMessage()]
    assert _inject == [], "达标却推送了告警 = 告警面恒真"


def test_threshold_is_the_board_one():
    """阈值单点锁定：本窗口判据用的就是 `COVERAGE_ABS_FLOOR_BOARD`（不是另造的第二个数）。"""
    assert cs.COVERAGE_ABS_FLOOR_BOARD == 300


# ---------- 丙 幂等 ----------

def test_idempotent_two_real_writes_same_day(monkeypatch):
    """幂等：同日**两次真实写入** ⇒ 行数不变、重复组 0。

    造法：假源只给 250 个板块（< 阈值）⇒ 第一窗写完仍不足 ⇒ 第二窗**会再真写一次**
    （这才测得到「重复写会不会长行」，否则第二窗直接 skip、测了个空）。
    """
    _seed(0)
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(250))
    calls = _spy_writer(monkeypatch)

    r1 = cs.run_board_catchup(today=FAKE_TODAY)
    n1 = _count()
    r2 = cs.run_board_catchup(today=FAKE_TODAY)
    n2 = _count()

    assert len(calls) == 2, "第二次必须也是真写（否则本用例测不到幂等）"
    assert r1["action"] == r2["action"] == "ran"
    assert n1 == n2 == 250, "同日重复写把行数写变了：%d → %d" % (n1, n2)
    assert _dups() == 0, "同日重复写产生了重复行"
    assert r2["dup_groups"] == 0
    assert r2["n_before"] == r2["n_after"] == 250


def test_rerun_after_reaching_floor_is_skip(monkeypatch):
    """幂等（另一半）：第一次补跑已达标 ⇒ 第二次**不再写**（库不变）。"""
    _seed(0)
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(350))
    calls = _spy_writer(monkeypatch)

    cs.run_board_catchup(today=FAKE_TODAY)
    res = cs.run_board_catchup(today=FAKE_TODAY)

    assert res["action"] == "skip" and res["reason"] == "达标", res
    assert len(calls) == 1, "已达标仍再写 = 白跑一次（且徒增风险）"
    assert _count() == 350 and _dups() == 0


def test_non_trade_day_skips(monkeypatch):
    """非交易日不出判：当日 0 行是**预期**，补跑/告警都不许动（同族见 `coverage_check_applicable`）。"""
    import app.utils.trade_calendar as tc

    _seed(0)
    monkeypatch.setattr(tc, "is_trade_day", lambda d=None: False)
    calls = _spy_writer(monkeypatch)

    res = cs.run_board_catchup(today=FAKE_TODAY)

    assert res["action"] == "skip" and res["reason"] == "non_trade_day", res
    assert len(calls) == 0 and _count() == 0


# ---------- 丁 判据口径 = BK 空间（不是总行数）· 2026-09-29 DSH 裁定 ----------
# 本单问题：`concept_board` 库内尚有 616 行 T 码（09-28 当天 387 行里 170 行是 T），
# 而判据原按**总行数** ⇒ T 行把行数顶过 300 ⇒ 判「达标」⇒ 不补跑 ⇒ **掩住 BK 真实缺口**。
# 故：判据只数 BK 行数；T 行存量不动（红线）；ERROR 文案同时给两个数。


def test_caliber_bk_count_not_total_rows():
    """口径单点锁定：`board_coverage_count` = BK 行数，`board_total_count` = 总行数。

    造 T=616 + BK=200（总 816 ≥ 300 但 BK < 300）⇒ 两个读数必须**分得开**。
    """
    _seed(200, t_n=616)
    assert _count() == 200, "判据口径必须只数 BK 行（旧口径按总行数会得 816）"
    assert _total_count() == 816, "总行数读数（只进文案）"


def test_t_rows_cannot_mask_bk_gap_catchup_runs(monkeypatch, caplog, _inject):
    """能红（A）：T=616 + BK=200 ⇒ 判「不足」**且补跑真被触发**，ERROR 里两个数都在。

    阴性对照（旧口径）见 `test_legacy_total_rows_caliber_would_skip_must_be_red`。
    """
    _seed(200, t_n=616)
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(350))
    calls = _spy_writer(monkeypatch)

    with caplog.at_level("ERROR", logger="concept_service"):
        res = cs.run_board_catchup(today=FAKE_TODAY)

    assert res["action"] == "ran" and res["reason"] == "不足", res
    assert res["n_before"] == 200 and res["n_total_before"] == 816, res
    assert len(calls) == 1, "T 掩护下 BK 不足却没真补跑 = 判据仍按总行数"
    assert res["n_after"] >= FLOOR and res["n_total_after"] >= 816, res
    errs = [r.getMessage() for r in caplog.records
            if r.levelname == "ERROR" and "写入窗口覆盖不足" in r.getMessage()]
    assert errs and "当日 BK 码行数 200 < 阈值 %d" % FLOOR in errs[0], errs
    assert "当日总行数 816 行" in errs[0] and "非 BK 码 616 行" in errs[0], errs[0]
    assert _inject, "T 掩护下的 BK 缺口必须推送（否则用户看不到）"


def test_legacy_total_rows_caliber_would_skip_must_be_red(monkeypatch):
    """能红对照（A 的阴性对照）：把口径**改回旧版（总行数）** ⇒ 同一库态必须判「达标、不补跑」。

    这是「判据改坏必须红」的同族要求：证明上一条红的是**判据口径**，不是别的巧合
    —— 若有人把 `board_coverage_count` 改回数总行数，上一条立刻失败（816 ≥ 300）。
    """
    _seed(200, t_n=616)
    real_bk_count = cs.board_coverage_count          # 先留真函数：patch 之后 `_count()` 也是旧口径
    monkeypatch.setattr(cs, "board_coverage_count", lambda db, today: cs.board_total_count(db, today))
    calls = _spy_writer(monkeypatch)

    res = cs.run_board_catchup(today=FAKE_TODAY)

    assert res["action"] == "skip" and res["reason"] == "达标", \
        "旧口径（总行数 816）本就判达标 —— 这正是被 T 行掩住缺口的机理：%s" % res
    assert len(calls) == 0, "旧口径下不该补跑（对照的就是这个『不跑』）"
    db = SessionLocal()
    try:
        assert real_bk_count(db, FAKE_TODAY) == 200, "对照下不许动库（BK 仍是 200）"
    finally:
        db.close()


def test_bk_sufficient_with_t_rows_no_catchup(monkeypatch, caplog, _inject):
    """阴性（B）：BK=350 + T=616 ⇒ **达标、不补跑**（T 行既不能顶达标、也不许造成假阳）。"""
    _seed(350, t_n=616)
    monkeypatch.setattr(cs, "fetch_concept_boards", lambda: _fake_source(0))
    calls = _spy_writer(monkeypatch)

    with caplog.at_level("ERROR", logger="concept_service"):
        res = cs.run_board_catchup(today=FAKE_TODAY)

    assert res["action"] == "skip" and res["reason"] == "达标", res
    assert res["n_before"] == 350 and res["n_total"] == 966, res
    assert len(calls) == 0, "BK 已达标仍补跑 = 判据恒真"
    assert _count() == 350 and _total_count() == 966, "达标下不许动库（T 行也不许被删）"
    assert not [r for r in caplog.records
                if r.levelname == "ERROR" and "写入窗口覆盖不足" in r.getMessage()]
    assert _inject == [], "达标却推送 = 告警面恒真"
