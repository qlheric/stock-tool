"""终极页选股层三态验收（DSH 单 `20260925-1840` · P1）。

被测判据：`app.services.ultimate_strategy_service._selection_state`（**唯一判据**，§二.4）。

三态定义（§二.1；② 的凭据口径按 `20260925-1921` §三.2 由 `evolution_round` 换成 `selection_run` 完成记录）：
  ① `ok`    ：该日选股层有记录 ⇒ 有候选
  ② `empty` ：0 条 **且** 该日 `selection_run` 完成记录在、`qualified_count == 0` ⇒ 已跑完、今日无合格
  ③ `failed`：其余（无完成记录 = 未跑/中断/指标未就绪；查询异常 = 失败）⇒ 告警态，带 reason ＋ 采集刻

★ 三态**造输入**（派单 §四.1）＝「完成记录在＋`>0`」／「完成记录在＋`0`」／「完成记录不在＋`0` 条」；
  桩只造输入数据，判据仍是生产那一行代码（`_selection_state`）。

★ 本文件的核心断言是**「②③ 同 `candidate_count` 却不同 `state`」** ——
  这正是 DSH 单 §一 要治的病（「零行」与「真无候选」同形）。若有人把判据退回
  「数组长度为 0 ⇒ 空态」（§二.3 明禁），本文件必然变红。

用合成日期 `1990-*`，不碰任何真实交易日数据。
"""
from __future__ import annotations

import pytest

TEST_DATE_OK = "1990-01-02"      # ① 有候选
TEST_DATE_EMPTY = "1990-01-03"   # ② 跑完但零候选（有轮次 ＋ 有完成记录）
TEST_DATE_FAILED = "1990-01-04"  # ③ 未跑（无轮次、零候选、无完成记录）
# ③ 的**第二条来路**（派单 `20260925-1840` §三.3 指定造的输入）：**轮次在、完成记录不在**。
# 它不参与 `ALL_DATES` 的三态互斥统计，只服务于下面那条**能红**断言。
TEST_DATE_ROUND_ONLY = "1990-01-05"
ALL_DATES = (TEST_DATE_OK, TEST_DATE_EMPTY, TEST_DATE_FAILED)
CLEANUP_DATES = ALL_DATES + (TEST_DATE_ROUND_ONLY,)
TEST_ROUND_NO = 900003           # 合成轮次号，远离真实序列


@pytest.fixture()
def _data(test_db_guard):
    """构造三态输入（测试库隔离 + 用后即清）。"""
    from app.core.database import SessionLocal
    from app.models.evolution import StrategyEvolution
    from app.models.master_strategy import EvolutionRound
    from app.models.selection_run import SelectionRun

    db = SessionLocal()
    try:
        for model in (StrategyEvolution, EvolutionRound, SelectionRun):
            db.query(model).filter(model.trade_date.in_(CLEANUP_DATES)).delete(
                synchronize_session=False
            )
        # ① 有候选：一条选股记录 ＋ 该日完成记录（合格 1 条）
        db.add(StrategyEvolution(trade_date=TEST_DATE_OK, strategy_type="screener_breakout",
                                 symbol="TEST90", ts_code="TEST90.SH", score=88.0))
        db.add(SelectionRun(trade_date=TEST_DATE_OK, ran_at="1990-01-02 20:05:00",
                            qualified_count=1, as_of=TEST_DATE_OK, strategies_attempted=13,
                            note="合成：跑完且 1 条合格"))
        # ② 零候选但「跑完了」：完成记录在（`qualified_count == 0`）、无选股记录
        #    （`evolution_round` 轮次也照造 —— 它是**登记字段**，用来钉「判定不再看轮次」）
        db.add(EvolutionRound(round_no=TEST_ROUND_NO, trade_date=TEST_DATE_EMPTY))
        db.add(SelectionRun(trade_date=TEST_DATE_EMPTY, ran_at="1990-01-03 20:06:00",
                            qualified_count=0, as_of=TEST_DATE_EMPTY, strategies_attempted=13,
                            note="合成：跑完但零合格"))
        # ③ 既无完成记录、也无选股记录（= 未跑）
        # ③ 第二条来路：**轮次在、完成记录不在** ⇒ 判据若退回 `round_exists` 就会错落 ②
        db.add(EvolutionRound(round_no=TEST_ROUND_NO + 1, trade_date=TEST_DATE_ROUND_ONLY))
        db.commit()
    finally:
        db.close()

    yield

    db = SessionLocal()
    try:
        test_db_guard(db)
        for model in (StrategyEvolution, EvolutionRound, SelectionRun):
            db.query(model).filter(model.trade_date.in_(CLEANUP_DATES)).delete(
                synchronize_session=False
            )
        db.commit()
    finally:
        db.close()


def _state(date: str) -> dict:
    from app.core.database import SessionLocal
    from app.services.ultimate_strategy_service import _selection_state

    db = SessionLocal()
    try:
        return _selection_state(db, date)
    finally:
        db.close()


# ---------------------------------------------------------------- 三态各自落地

def test_state_ok_when_picks_exist(_data):
    """① 有候选 ⇒ ok。"""
    st = _state(TEST_DATE_OK)
    assert st["state"] == "ok"
    assert st["evidence"]["candidate_count"] == 1
    assert st["as_of"] == TEST_DATE_OK
    assert st["checked_at"]  # 采集刻必须非空


def test_state_empty_when_round_exists_without_picks(_data):
    """② 跑完了但零候选 ⇒ empty（正常空态）。"""
    st = _state(TEST_DATE_EMPTY)
    assert st["state"] == "empty"
    assert st["evidence"]["candidate_count"] == 0
    assert st["evidence"]["round_exists"] is True
    assert st["evidence"]["round_no"] == TEST_ROUND_NO


def test_state_failed_when_no_round_and_no_picks(_data):
    """③ 未跑 ⇒ failed，且**带失败原因与采集刻**（§二.1）。"""
    st = _state(TEST_DATE_FAILED)
    assert st["state"] == "failed"
    assert st["evidence"]["candidate_count"] == 0
    assert st["evidence"]["round_exists"] is False
    assert st["reason"], "failed 态必须带原因"
    assert st["checked_at"], "failed 态必须带采集刻"
    assert TEST_DATE_FAILED in st["reason"], "原因里应指明日期，便于对账"


# ------------------------------------------------- 能红断言（判据被改坏时必须失败）

def test_state_failed_when_round_exists_without_completion_record(_data):
    """★ 派单 `20260925-1840` §三.3 指定的能红输入：**有轮次 ＋ 选股侧 0 条 ⇒ ③ `failed`**。

    这条钉的是「② 的凭据**不是** `evolution_round`」：
    判据一旦退回 bare `round_exists`（本单 §三.1 明禁），本日期**立刻从 `failed` 变 `empty`** ⇒ 红。
    `round_exists is True` 与 `state == "failed"` **同时成立**，正是「轮次在」不构成「跑完了」的实证。
    """
    st = _state(TEST_DATE_ROUND_ONLY)
    assert st["evidence"]["round_exists"] is True, "夹具应造出轮次（否则本断言验不到东西）"
    assert st["evidence"]["candidate_count"] == 0
    assert st["evidence"]["run_ran_at"] is None, "无完成记录 ⇒ 三项应为 None（不是 0）"
    assert st["state"] == "failed", "有轮次 ＋ 0 条 ⇒ 必须落 ③（`jobs.py:460` 同一口径）"
    assert "未产出" in st["reason"]


def test_empty_and_failed_share_count_but_differ_in_state(_data):
    """★ ②③ **同 `candidate_count == 0`** 却必须落**不同** `state`。

    这条是「零行 → 空态」这一退化实现的**证伪器**：一旦判据退回按数组长度判，
    两者会同时为 `empty`，本断言立刻红。
    """
    empty = _state(TEST_DATE_EMPTY)
    failed = _state(TEST_DATE_FAILED)
    assert empty["evidence"]["candidate_count"] == failed["evidence"]["candidate_count"] == 0
    assert empty["state"] != failed["state"]


def test_empty_and_failed_have_distinct_wording(_data):
    """§二.2 禁令：**不许用同一句文案覆盖 ②③**。"""
    assert _state(TEST_DATE_EMPTY)["reason"] != _state(TEST_DATE_FAILED)["reason"]
    assert "已跑完" in _state(TEST_DATE_EMPTY)["reason"]
    assert "未产出" in _state(TEST_DATE_FAILED)["reason"]


def test_three_states_are_mutually_exclusive(_data):
    """三态互斥：同一输入不得同时落两态；三日期合计恰好覆盖三态各一次。"""
    got = [_state(d)["state"] for d in ALL_DATES]
    assert got == ["ok", "empty", "failed"]
    assert len(set(got)) == 3


def test_state_is_not_a_function_of_row_count(_data):
    """`state` 不得由「行数」唯一决定（§二.3）：存在**行数相同、状态不同**的真实输入。"""
    by_count: dict[int, set[str]] = {}
    for d in ALL_DATES:
        st = _state(d)
        by_count.setdefault(st["evidence"]["candidate_count"], set()).add(st["state"])
    # 行数 0 对应两种状态 ⇒ 判据带上了「完成标记」这一额外信息
    assert by_count[0] == {"empty", "failed"}


# -------------------------------------------------------------- 边界：无日期

def test_state_failed_when_date_missing():
    """无数据日期（kline_daily 为空）⇒ failed，不许崩、不许默认成「无候选」。"""
    st = _state("")
    assert st["state"] == "failed"
    assert st["reason"]
    assert st["evidence"]["round_exists"] is False


def test_exception_in_query_degrades_to_failed(monkeypatch):
    """查询异常 ⇒ failed（带异常原因），不得抛出到接口层。"""
    from app.services import ultimate_strategy_service as svc

    class _Boom:
        def execute(self, *a, **kw):
            raise RuntimeError("boom-db")

    st = svc._selection_state(_Boom(), TEST_DATE_OK)
    assert st["state"] == "failed"
    assert "boom-db" in st["reason"]
    assert st["checked_at"]


# ------------------------------------------------- 总装层：字段真的透到接口

def test_payload_carries_selection_state():
    """§二.3：接口返回体里必须带 `selection_state`（判据落在后端，前端只呈现）。"""
    from app.services.ultimate_strategy_service import get_ultimate_strategy

    payload = get_ultimate_strategy("1990-12-31")  # 任意日期，避免依赖真实最新日
    assert "selection_state" in payload
    for key in ("state", "reason", "as_of", "checked_at", "evidence"):
        assert key in payload["selection_state"], f"缺字段 {key}"
    assert payload["selection_state"]["state"] in {"ok", "empty", "failed"}
    # 三层与状态判定共用同一 date（原先三层各自 _latest_trade_date 会分叉）
    assert payload["decision"]["date"] == payload["selection_state"]["as_of"] == "1990-12-31"
