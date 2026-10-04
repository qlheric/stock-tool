"""风控心跳：留痕 + 只读聚合接口单测（DSH `20260923-1610` §二）。

三条硬要求各有对应用例：
  · 硬要求 2「**每轮必写**留痕」 ⇒ `test_心跳_*`（含异常路径 / 缺字段倾向报坏）
  · 硬要求 3「**未知必须是未知**」 ⇒ `test_无日志_*` / `test_未留痕的job_*`
  · 硬要求 4「带 `as_of`」 ⇒ `test_响应自带as_of`

夹具日志格式**逐字节取自真实件** `logs/data-20260923.log`（R383 教训：
夹具形状必须与生产取数同构，否则被测面被缩小到夹具自己）。
"""

from __future__ import annotations

import datetime as dt
import logging

import pytest

from app.core.database import SessionLocal
from app.services import heartbeat_service as HB
from app.services.realtime_alert_service import _heartbeat_logged

_LOGGER_NAME = "stocktool.data.realtime_alert"


class _Sink(logging.Handler):
    """直挂到目标 logger 的收集器（conftest 把文件 handler 换成 NullHandler，
    且不依赖 propagate ⇒ 不靠 caplog，避免夹具与生产取数不同构）。"""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def sink():
    handler = _Sink()
    lg = logging.getLogger(_LOGGER_NAME)
    lg.addHandler(handler)
    lg.setLevel(logging.INFO)
    try:
        yield handler
    finally:
        lg.removeHandler(handler)


def _msgs(sink) -> list[str]:
    return [r.getMessage() for r in sink.records]


# ---------- 硬要求 2：每轮必写留痕 ----------


def test_心跳_成功轮也必须写(sink):
    """**核心判据**：跑成功也要留一行 —— 「只在坏时出现」的证据没有区分力。"""

    @_heartbeat_logged
    def _ok():
        return {"checked": 5, "triggered": 0, "failed": 0, "degraded": False}

    _ok()
    assert len(sink.records) == 1, "成功轮必须写且只写一行"
    assert "心跳 realtime_alert checked=5 triggered=0 failed=0 degraded=False" in _msgs(sink)[0]


def test_心跳_异常路径也必须写(sink):
    """未预期异常也要留痕，否则「轮次凭空少一行」无从归因。"""

    @_heartbeat_logged
    def _boom():
        raise RuntimeError("行情源炸了")

    with pytest.raises(RuntimeError):
        _boom()
    assert "failed=1" in _msgs(sink)[0]
    assert "degraded=True" in _msgs(sink)[0]


def test_心跳_缺字段倾向报坏不报绿(sink):
    """旧版返回体没有 `failed`/`degraded` ⇒ 必须按「坏」计，不许默认绿。"""

    @_heartbeat_logged
    def _legacy():
        return {"checked": 3, "triggered": 0, "hits": []}

    _legacy()
    assert "checked=3 triggered=0 failed=1 degraded=True" in _msgs(sink)[0]


def test_心跳_行可被接口解析回读(sink):
    """写出去的行必须能被 `heartbeat_service` 正则原样解析（写/读同构）。"""

    @_heartbeat_logged
    def _ok():
        return {"checked": 7, "triggered": 0, "failed": 0, "degraded": False}

    _ok()
    line = f"2026-09-23 16:10:00,123 | INFO    | {_LOGGER_NAME} | {_msgs(sink)[0]} | task_id=x@1"
    m = HB._HEARTBEAT_RE.match(line)
    assert m, "心跳行未被解析器认领（写/读口径已漂移）"
    assert (int(m["checked"]), int(m["triggered"]), int(m["failed"])) == (7, 0, 0)
    assert m["degraded"] == "False"


# ---------- 日志解析（合成件格式取自真实日志） ----------


def _write_log(tmp_path, lines: list[str], date: str | None = None):
    """写当日日志夹具。

    ⚠ **文件名必须与被测代码实际取日志的日期一致**：
    `get_overview()` 内部用 `now.date()`，而 `_read_sources(d)` 用显式传入的日期。
    首版把文件名硬编码成 `data-20260923.log` ⇒ **只有 2026-09-23 当天能过**，
    次日 `get_overview` 找不到当日日志 ⇒ 永久红（**日期炸弹**，2026-09-24 实测暴露）。
    ⇒ 默认按**今天**命名；需要固定日期的用例（如测 `_read_sources`）显式传 `date=`。
    """
    d = date or dt.date.today().isoformat()
    p = tmp_path / f"data-{d.replace('-', '')}.log"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def test_解析_任务包裹行与心跳行(tmp_path, monkeypatch):
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    _write_log(tmp_path, [
        "2026-09-23 14:50:00,006 | INFO    | stocktool.data.jobs | "
        "========== 任务开始: 秒级实时预警 ========== | task_id=秒级实时预警@a",
        "2026-09-23 14:50:00,863 | INFO    | stocktool.data.jobs | "
        "========== 任务结束: 秒级实时预警 ========== | task_id=秒级实时预警@a",
        "2026-09-23 14:50:00,900 | INFO    | stocktool.data.realtime_alert | "
        "心跳 realtime_alert checked=5 triggered=0 failed=0 degraded=False"
        " covered=5 expected=5 | task_id=秒级实时预警@a",
    ], date="2026-09-23")
    job_last, rounds, _, _gap = HB._read_sources("2026-09-23")
    assert job_last["秒级实时预警"]["end"] == "2026-09-23 14:50:00"
    assert rounds == [{"round_time": "2026-09-23 14:50:00", "checked": 5,
                       "triggered": 0, "failed": 0, "degraded": False,
                       "covered": 5, "expected": 5}]


def test_解析_旧格式行缺covered不编零(tmp_path, monkeypatch):
    """**向后兼容**（派单 `20260924-0011`）：加字段前写下的旧心跳行**必须仍能解析**，
    且 `covered` / `expected` 透出 `None`（unknown），**不许编 0**。

    阳性对照：若把正则的这两个字段做成**必填**，下面这行会整条解析失败 ⇒ 本轮凭空消失
    —— 那正是「加个字段把旧留痕全丢了」。
    """
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    _write_log(tmp_path, [
        "2026-09-23 14:50:00,900 | INFO    | stocktool.data.realtime_alert | "
        "心跳 realtime_alert checked=5 triggered=0 failed=0 degraded=False | task_id=x",
    ], date="2026-09-23")
    _, rounds, _, _gap = HB._read_sources("2026-09-23")
    assert len(rounds) == 1, "旧格式行必须仍被认领（否则历史轮次静默丢失）"
    assert rounds[0]["covered"] is None and rounds[0]["expected"] is None


# ---------- 硬要求 3：未知必须是未知 ----------


def test_无日志_必须是unknown不是ok(tmp_path, monkeypatch):
    """没有日志 ⇒ `unknown` + `last_success=null`，**不许**返回 `ok`/`0` 冒充正常。"""
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    db = SessionLocal()
    try:
        out = HB.get_overview(db)
    finally:
        db.close()
    assert out["alert_heartbeat"] == []
    assert out["alert_heartbeat_status"] == "unknown", "0 轮心跳必须显式 unknown"
    assert all(j["last_success"] is None for j in out["jobs"])
    assert all(j["last_status"] == "unknown" for j in out["jobs"]), "无留痕不得判 ok"
    assert out["today_log_checked"] == 0


def test_未留痕的job_不得判ok(tmp_path, monkeypatch):
    """`heartbeat` job 走 `@task_logged`（不落包裹行）⇒ 有别的 job 在跑也必须是 unknown。"""
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    # 毫秒段不可省：生产 formatter 恒带 `,mmm`，夹具少写它 = 与生产不同构
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + ",000"
    _write_log(tmp_path, [
        f"{now} | INFO    | stocktool.data.jobs | "
        "========== 任务结束: 秒级实时预警 ========== | task_id=x",
    ])
    db = SessionLocal()
    try:
        out = HB.get_overview(db)
    finally:
        db.close()
    by_name = {j["name"]: j for j in out["jobs"]}
    assert by_name["realtime_alert"]["last_status"] == "ok"
    assert by_name["heartbeat"]["last_status"] == "unknown"
    assert by_name["heartbeat"]["last_success"] is None


# ---------- 硬要求 4：as_of ----------


def test_响应自带as_of(tmp_path, monkeypatch):
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    db = SessionLocal()
    try:
        out = HB.get_overview(db)
    finally:
        db.close()
    dt.datetime.strptime(out["as_of"], HB._TFMT)   # 可解析 ⇒ 面板能判自己活没活着
    assert out["trading_date"] == dt.date.today().isoformat()
    assert len(out["jobs"]) == 5, "契约固定 5 个 job，不得增删"


# ---------- 分类阈值 ----------


def test_分类_四态():
    now = dt.datetime(2026, 9, 23, 16, 0, 0)
    f = lambda h, m=0: (now - dt.timedelta(hours=h, minutes=m)).strftime(HB._TFMT)
    assert HB._classify(None, None, 2, now) == "unknown"
    assert HB._classify(f(0, 1), None, 2, now) == "ok"        # 1min < 2×2min
    assert HB._classify(f(0, 10), None, 2, now) == "warn"     # 10min ∈ (4, 12]
    assert HB._classify(f(2), None, 2, now) == "error"        # 2h > 12min
    assert HB._classify(f(0, 1), f(0, 0, ), 2, now) == "error"  # 有更新的异常


# ---------- 收盘静默（否则每天 15:00 后面板整屏红）----------


def test_收盘静默_当日有留痕不报error():
    """阳性：16:00 看 14:58 的盘中成功留痕 ⇒ `ok`（本就不该再跑）。"""
    now = dt.datetime(2026, 9, 23, 16, 0, 0)
    assert HB._classify("2026-09-23 14:58:00", None, 2, now, "15:05") == "ok"


def test_收盘静默_静默点前仍须报error():
    """**阴性对照**：同样在 15:00（未到静默点），一条**超期**留痕必须仍报 `error` ——
    静默豁免不得把**盘中的真停摆**一起放行。

    留痕取 14:40 而非 14:58：后者距 15:00 只 2 分钟，本来就在 `ok` 窗口内，
    会红的是夹具而不是被测逻辑（`#123②`：断言 FAIL 先怀疑断言）。
    """
    now = dt.datetime(2026, 9, 23, 15, 0, 0)      # "15:00" < "15:05" ⇒ 未到静默点
    assert HB._classify("2026-09-23 14:40:00", None, 2, now, "15:05") == "error"
    # 同一条留痕一旦过了静默点 ⇒ 转 ok，证明豁免确实由 `quiet_after` 这一根开关控制
    assert HB._classify("2026-09-23 14:40:00", None, 2,
                        dt.datetime(2026, 9, 23, 16, 0, 0), "15:05") == "ok"


def test_收盘静默_隔日留痕不得被豁免():
    """昨日留痕 ≠ 今日跑过 —— 同样过了静默点，仍须报错。"""
    now = dt.datetime(2026, 9, 24, 16, 0, 0)
    assert HB._classify("2026-09-23 14:58:00", None, 2, now, "15:05") == "error"


def test_收盘静默_全天无留痕仍是unknown():
    """静默豁免**不掩盖真故障**：全天没成功过 ⇒ 仍是 `unknown`。"""
    now = dt.datetime(2026, 9, 23, 16, 0, 0)
    assert HB._classify(None, None, 2, now, "15:05") == "unknown"


# ---------- 硬要求 4：端到端验收（构造「必然发生」的输入）----------


def test_端到端_必然降级输入必须报出degraded_true(tmp_path, monkeypatch, sink):
    """派单 `20260924-0011` 硬要求 4 —— **只贴「接口返回 200」不算验收**。

    构造「必然发生」的输入：白名单请求 **2 只**，行情源**只回 1 只**
    （`999999.SZ` 不存在 ⇒ 源返回缺只，**且不抛异常** —— 这正是 2026-09-23
    秒级预警静默失效的真实形态：请求全形码 ⇒ 适配器返回 `[]` ⇒ 不抛 ⇒ 日志全绿）。

    验两层（缺一不算）：
      ① **源头翻起来**：留痕行 `degraded=True` 且 `covered=1 < expected=2`；
      ② **接口真透出**：`get_overview().realtime_alert.degraded is True`，
         且同源恒等式 `degraded == (covered < expected)` 成立。
    """
    from app.services import realtime_alert_service as RA

    monkeypatch.setattr(RA, "build_watchlist", lambda db=None: {
        "codes": ["600000.SH", "999999.SZ"],
        "stops": {"600000.SH": 1.0, "999999.SZ": 1.0},
        "sources": {"600000.SH": "测试", "999999.SZ": "测试"},
    })
    # 行情源只回 1 只，**不抛异常**（静默缺只 = 事故形态，不是异常路径）
    monkeypatch.setattr(
        "app.collectors.tencent_quote_adapter.TencentQuoteAdapter.get_quotes",
        lambda self, syms: [{"symbol": "600000", "close": 10.0, "name": "浦发银行"}],
    )

    db = SessionLocal()
    try:
        out = RA.check_realtime_alerts(push=False, db=db)
    finally:
        db.close()

    assert out["degraded"] is True, "行情缺只必须判降级"
    assert (out["covered"], out["expected"]) == (1, 2)
    assert out["degraded"] == (out["covered"] < out["expected"]), "判据必须同源"

    # 把这一轮**真实写出的日志行**原样回灌给聚合层（写/读同构，不另造夹具）
    line = next(m for m in _msgs(sink) if "心跳 realtime_alert" in m)
    assert "degraded=True" in line and "covered=1 expected=2" in line

    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    _write_log(tmp_path, [
        f"{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')},000"
        f" | INFO    | {_LOGGER_NAME} | {line} | task_id=x",
    ])
    db = SessionLocal()
    try:
        data = HB.get_overview(db)
    finally:
        db.close()

    ra = data["realtime_alert"]
    assert ra["degraded"] is True, "接口必须真的报出 degraded=true —— 这是本单的存在理由"
    assert (ra["covered"], ra["expected"]) == (1, 2)
    assert ra["degraded_criterion_consistent"] is True, "同源恒等式必须成立"
    assert ra["last_success_at"] is not None, "本轮 failed=0 ⇒ 应记为最近成功轮"


def test_端到端_无留痕时三个新字段必须是null而不是0(tmp_path, monkeypatch):
    """**阴性对照**：没有留痕 ⇒ `realtime_alert` 三格必须 `None`（unknown），
    **不许用 0 冒充**「查过了、是 0」—— 两者在前端长得一样绿（本模块头注释的硬要求 3）。"""
    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    db = SessionLocal()
    try:
        data = HB.get_overview(db)
    finally:
        db.close()
    ra = data["realtime_alert"]
    assert (ra["covered"], ra["expected"], ra["degraded"]) == (None, None, None)
    assert ra["degraded_criterion_consistent"] is None, "缺数据不得报 True/False 冒充结论"
    assert ra["rounds_observed"] == 0


def test_接口层_降级可从HTTP响应读出(tmp_path, monkeypatch):
    """**接口层端到端**：走真实 HTTP 路由，证明 `degraded=true` 是**从接口里读得出来**的，
    而不只是 service 层函数返回值里对（`20260923-2112` 元纪律：只贴「返回 200」不算验收）。

    用 `TestClient(app).get(...)` 直连（**不进入 `with`** ⇒ 不触发 lifespan，
    避免跑 `start_scheduler` / 写 `scheduler_alive.txt` 等启动副作用）。
    """
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(HB, "LOG_DIR", tmp_path)
    _write_log(tmp_path, [
        f"{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')},000"
        f" | INFO    | {_LOGGER_NAME} | 心跳 realtime_alert checked=2 triggered=0"
        f" failed=0 degraded=True covered=1 expected=2 | task_id=x",
    ])
    r = TestClient(app).get("/api/v1/heartbeat/overview")
    assert r.status_code == 200
    ra = r.json()["data"]["realtime_alert"]
    assert ra["degraded"] is True, "接口必须真的报出 degraded=true"
    assert (ra["covered"], ra["expected"]) == (1, 2)
    assert ra["degraded_criterion_consistent"] is True
