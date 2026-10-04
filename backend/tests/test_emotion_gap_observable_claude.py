"""情绪落库闸的「缺行可观测」测试（派单 `20261004-0850` · r513）。

覆盖该单 §一 四条：
  1) **缺行可观测**：闸拒绝 ⇒ 落一条**程序可读**行，`heartbeat_service` 能解析成 `emotion_gap`；
  2) **可红**：闸拒绝输入 ⇒ 观测**必亮**；正常日 ⇒ **不误亮**（两次读数）；
  3) **不改闸判定**：拒仍是拒（返回 `False` 且**不落库**），只是把原因显形；
  4) 只加观测：不碰 `activity` 列（本件不涉该列）。

打桩口径：换 `emotion_service.calc_emotion` / `save_emotion`，**不碰生产库、不打真网络**。
"""
from __future__ import annotations

import datetime as dt
import logging

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.services import emotion_service as EM
from app.services import heartbeat_service as HB

_JOBS_LOGGER = "stocktool.data.jobs"   # 与 `_WRAP_RE` 取数口径同一 logger

TEST_ENGINE = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
TEST_SESSION = sessionmaker(bind=TEST_ENGINE, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def _patch_db(monkeypatch):
    """独立内存库，不污染开发库（沿用 test_alert*.py 口径）。"""
    from app.core import database as db_module
    from app.core.database import Base

    monkeypatch.setattr(db_module, "engine", TEST_ENGINE)
    monkeypatch.setattr(db_module, "SessionLocal", TEST_SESSION)
    monkeypatch.setattr(EM, "SessionLocal", TEST_SESSION)
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


class _Sink(logging.Handler):
    """直挂目标 logger 的收集器（conftest 把文件 handler 换 NullHandler ⇒ 不靠 caplog）。"""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def sink():
    h = _Sink()
    lg = logging.getLogger(_JOBS_LOGGER)
    lg.addHandler(h)
    lg.setLevel(logging.INFO)
    try:
        yield h
    finally:
        lg.removeHandler(h)


def _gap_msgs(sink) -> list[str]:
    return [r.getMessage() for r in sink.records if "情绪落库缺行" in r.getMessage()]


def _write_log(tmp_path, lines: list[str], date: str | None = None):
    """写当日日志夹具（文件名须与被测代码实际取用的日期一致 —— R383 教训）。"""
    d = date or dt.date.today().isoformat()
    p = tmp_path / f"data-{d.replace('-', '')}.log"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def _overview():
    db = TEST_SESSION()
    try:
        return HB.get_overview(db)
    finally:
        db.close()


# ---------- §一.1 + §一.2 阳性：闸拒绝 ⇒ 观测必亮 ----------


def test_可红_闸拒绝时观测必亮(sink, tmp_path, monkeypatch):
    """**核心判据**：错位快照（行标今日、乐咕给另一交易日）⇒ 闸必拒 ⇒ 观测必亮。

    验两层（缺一不算，沿用 `20260924-0011` 元纪律）：
      ① **源头翻起来**：日志确落「情绪落库缺行」行，带 行数/原因/快照日；
      ② **接口真透出**：把该行**原样**回灌聚合层 ⇒ `emotion_gap` 非 null。
    """
    today = dt.date.today().isoformat()
    monkeypatch.setattr(EM, "calc_emotion", lambda: {
        "trade_date": today, "legu_snapshot_date": "2026-08-14", "emotion_score": 50,
    })
    monkeypatch.setattr(EM, "save_emotion",
                        lambda r: pytest.fail("闸拒绝时**不得**落库（宁缺毋滥）"))

    from app.collectors.jobs import _run_emotion_daily

    _run_emotion_daily()

    msgs = _gap_msgs(sink)
    assert len(msgs) == 1, "闸拒绝必须落且只落一条缺行状态行"
    line = msgs[0]
    assert f"date={today}" in line and "rows=0" in line
    assert "reason=legu_snapshot_mismatch" in line
    assert "legu_snapshot_date=2026-08-14" in line
    assert f"rejected_trade_date={today}" in line

    # —— 写/读同构：把真实写出的行回灌，不另造夹具
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    _write_log(tmp_path, [
        f"{dt.datetime.now():%Y-%m-%d %H:%M:%S},000 | INFO    | {_JOBS_LOGGER} | "
        f"{line} | task_id=x",
    ])
    g = _overview()["emotion_gap"]
    assert g is not None, "接口必须真的报出 emotion_gap —— 这是本单的存在理由"
    assert g["rows"] == 0 and g["reason"] == "legu_snapshot_mismatch"
    assert g["legu_snapshot_date"] == "2026-08-14"
    assert g["rejected_trade_date"] == today


def test_可红_当日K线未入库也亮(sink, monkeypatch):
    """第二支拒绝（`trade_date < today`）⇒ 同样必亮，且 `rejected_trade_date` 指向旧日。"""
    old = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    monkeypatch.setattr(EM, "calc_emotion",
                        lambda: {"trade_date": old, "emotion_score": 30})
    monkeypatch.setattr(EM, "save_emotion", lambda r: pytest.fail("被拒不得落库"))

    from app.collectors.jobs import _run_emotion_daily

    _run_emotion_daily()

    line = _gap_msgs(sink)[0]
    assert "reason=stale_kline" in line
    assert f"rejected_trade_date={old}" in line
    assert "legu_snapshot_date=-" in line          # 该支没有快照日 ⇒ `-`（不编值）


# ---------- §一.2 阴性：正常日不误亮 ----------


def test_阴性_正常日不落该行且接口为空(sink, tmp_path, monkeypatch):
    """正常日（闸放行）⇒ **不落该行** ⇒ `emotion_gap is None`。否则面板天天误亮。"""
    today = dt.date.today().isoformat()
    monkeypatch.setattr(EM, "calc_emotion",
                        lambda: {"trade_date": today, "emotion_score": 50})  # 无快照键 ⇒ 旧路径放行
    monkeypatch.setattr(EM, "save_emotion", lambda r: None)                 # 不真写库

    from app.collectors.jobs import _run_emotion_daily

    _run_emotion_daily()

    assert _gap_msgs(sink) == [], "正常日不得落缺行行"
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    _write_log(tmp_path, [
        f"{dt.datetime.now():%Y-%m-%d %H:%M:%S},000 | INFO    | {_JOBS_LOGGER} | "
        f"情绪落库 {today}: score=50 phase=回暖 prev涨停表现=None | task_id=x",
    ])
    assert _overview()["emotion_gap"] is None


# ---------- §一.3 闸判定未改 ----------


def test_闸判定未改_三支原因码且仍拒绝(monkeypatch):
    """`reason_out` 只**回填原因**，不改判定：三支仍返回 `False`、仍不写库。"""
    today = dt.date.today().isoformat()
    old = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    monkeypatch.setattr(EM, "save_emotion", lambda r: pytest.fail("被拒不得落库"))

    for result, expect in [
        ({}, "no_trade_date"),
        ({"trade_date": old}, "stale_kline"),
        ({"trade_date": today, "legu_snapshot_date": "2026-08-14"}, "legu_snapshot_mismatch"),
    ]:
        ro: dict = {}
        assert EM.save_emotion_if_ready(result, reason_out=ro) is False
        assert ro["reason"] == expect
        assert "legu_snapshot_date" in ro

    # 不传 `reason_out` ⇒ **空操作**，与旧版逐位一致
    assert EM.save_emotion_if_ready({}) is False


# ---------- 解析口径：不得把别的行认成缺行 ----------


def test_解析_别名行不被误认(tmp_path, monkeypatch):
    """任务包裹行 / 正常落库行（含「情绪落库 <日期>: ...」）**不得**被认成缺行。"""
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    today = dt.date.today().isoformat()
    _write_log(tmp_path, [
        f"{dt.datetime.now():%Y-%m-%d %H:%M:%S},000 | INFO    | {_JOBS_LOGGER} | "
        f"========== 任务结束: 情绪落库 ========== | task_id=x",
        f"{dt.datetime.now():%Y-%m-%d %H:%M:%S},000 | INFO    | {_JOBS_LOGGER} | "
        f"情绪落库 {today}: score=50 phase=回暖 prev涨停表现=None | task_id=x",
    ])
    assert HB._read_sources(today)[3] is None
    assert _overview()["emotion_gap"] is None
