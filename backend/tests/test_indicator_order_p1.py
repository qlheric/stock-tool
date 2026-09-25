"""P1「指标就绪序位」+ 21:00 兜底判据 测试 —— 派单 `20260916-1755` 配套。

覆盖 DSH 派单 §三 的三条验收判据（**全部用假 session / monkeypatch，不落任何真实数据**；
conftest 已把 DB 改绑测试库，本文件不碰生产库）：

- 判据① **兜底解冻**：当日选股侧记录 = 0 ⇒ 21:00 兜底仍执行 `record_daily_strategies`；
  **阳性对照**：> 0 ⇒ 仍跳过（防护本意不变）。
- 判据② **序位**：`kline MAX == today` ⇒ 触发指标计算；未达 ⇒ **不入场** + 留可 grep 理由行。
- 判据③ **P0-a 不回退**：窗口仍张开时 `assert_indicator_ready` 仍**显式失败**（不返回 0 命中）。

为何要这三条而不是「跑一遍全市场」：全市场指标重算实测 **12m35s~30m17s**，
不适合做单测；而本单的**新逻辑**全在「入场判据 / 跳过判据」两个布尔上 ⇒ 单测直接打这两个布尔。
"""
from __future__ import annotations

import datetime as dt

import pytest


# ---------------- 假 session（两种读法：scalar / first） ----------------
class _FakeQuery:
    def __init__(self, val):
        self._val = val

    def filter(self, *a, **k):
        return self

    def scalar(self):
        return self._val

    def first(self):
        return self._val


class _FakeSession:
    def __init__(self, val):
        self._val = val

    def query(self, *a, **k):
        return _FakeQuery(self._val)

    def close(self):
        pass


class _SeqSession:
    """按调用序返回多个值（`assert_indicator_ready` 要连读 kline MAX / indicator MAX）。"""

    def __init__(self, vals):
        self._vals = list(vals)

    def execute(self, *a, **k):
        val = self._vals.pop(0)
        return _FakeQuery(val)


# ---------------- 判据②：序位（数据依赖驱动） ----------------
def _patch_trigger(monkeypatch, k_max):
    """把 `_run_indicator_after_kline` 的取数换成 k_max，并记录「是否触发」与日志行。"""
    import app.collectors.jobs as jobs

    calls: list[str] = []
    logs: list[str] = []
    monkeypatch.setattr("app.core.database.SessionLocal", lambda: _FakeSession(k_max))
    monkeypatch.setattr(jobs, "_run_indicator_refresh", lambda: calls.append("refresh"))
    monkeypatch.setattr(jobs.logger, "info", lambda msg, *a, **k: logs.append(msg % a if a else msg))
    return calls, logs


def test_judge2_triggered_when_kline_ready(monkeypatch):
    """kline_daily MAX == today（当日 bar 已落库）⇒ 必须触发指标计算。"""
    import app.collectors.jobs as jobs

    today = dt.date.today().isoformat()
    calls, logs = _patch_trigger(monkeypatch, today)

    jobs._run_indicator_after_kline()

    assert calls == ["refresh"], "当日 bar 已落库却未触发指标计算"
    assert any("已触发并完成" in m for m in logs), f"缺完成回执行: {logs}"


def test_judge2_skips_and_logs_when_kline_late(monkeypatch):
    """kline 未达（当日 bar 未落库）⇒ 不入场，且**必须留下可 grep 的理由行**。"""
    import app.collectors.jobs as jobs

    calls, logs = _patch_trigger(monkeypatch, "2026-09-15")

    jobs._run_indicator_after_kline()

    assert calls == [], "kline 未达却仍算了指标（会反向张开长窗）"
    hits = [m for m in logs if jobs._INDICATOR_LINK_MARK in m]
    assert hits, f"未达路径没有可 grep 的理由行: {logs}"
    assert "2026-09-15" in hits[0] and "未入场" in hits[0], hits[0]


def test_judge2_posttrade_calls_trigger(monkeypatch):
    """`job_posttrade` 必须把联动步骤挂上（否则前移等于没落）。"""
    import app.collectors.jobs as jobs
    import app.services.fetch_service as fs

    steps: list[str] = []
    monkeypatch.setattr(jobs, "is_trade_day", lambda *a, **k: True)
    monkeypatch.setattr(fs, "fetch_daily_kline_safe", lambda **k: steps.append("kline"))
    monkeypatch.setattr(jobs, "_run_industry_flows", lambda: steps.append("flows"))
    monkeypatch.setattr(jobs, "_run_margin", lambda: steps.append("margin"))
    monkeypatch.setattr(jobs, "_run_futures", lambda: steps.append("futures"))
    monkeypatch.setattr(jobs, "_run_market", lambda: steps.append("market"))
    monkeypatch.setattr(jobs, "_run_indicator_after_kline", lambda: steps.append("indicator"))

    jobs.job_posttrade()

    assert steps[-1] == "indicator", f"指标联动不在写库末尾: {steps}"
    assert steps.index("kline") < steps.index("indicator"), "指标联动必须排在 K 线之后"


# ---------------- 判据①：兜底解冻（含阳性对照） ----------------
def _patch_fallback(monkeypatch, rec_n):
    import app.collectors.jobs as jobs
    import app.services.evolution_service as evo
    import app.services.fetch_service as fs
    import app.services.master_strategy_service as mss

    calls: list[str] = []
    monkeypatch.setattr(jobs, "is_trade_day", lambda *a, **k: True)
    monkeypatch.setattr(jobs, "_evolution_paused", lambda: False)
    monkeypatch.setattr(fs, "kline_completeness", lambda *a, **k: {"need": False})
    monkeypatch.setattr("app.core.database.SessionLocal", lambda: _FakeSession(object()))
    monkeypatch.setattr(jobs, "_screener_record_count", lambda db, today: rec_n)
    monkeypatch.setattr(evo, "record_daily_strategies", lambda: calls.append("record"))
    monkeypatch.setattr(evo, "backfill_evolution", lambda: calls.append("backfill"))
    monkeypatch.setattr(evo, "refine_skills", lambda: calls.append("refine"))
    monkeypatch.setattr(mss, "run_evolution_round", lambda: calls.append("round") or {})
    return calls


def test_judge1_fallback_runs_record_when_zero_records(monkeypatch):
    """轮次在但当日选股侧 0 条 ⇒ 「没记到东西」不算已完成 ⇒ 必须执行 record。"""
    import app.collectors.jobs as jobs

    calls = _patch_fallback(monkeypatch, rec_n=0)

    jobs._run_evolution_fallback()

    assert "record" in calls, "选股侧 0 条仍跳过 record —— 0 样本被永久锁死（本单要治的病）"
    assert "round" in calls, "未跳过时应走完兜底全链"


def test_judge1_fallback_skips_when_records_exist(monkeypatch):
    """阳性对照：选股侧有记录 + 轮次在 ⇒ 仍跳过 record，防护本意不变。"""
    import app.collectors.jobs as jobs

    calls = _patch_fallback(monkeypatch, rec_n=95)

    jobs._run_evolution_fallback()

    assert "record" not in calls, "选股侧已有记录却重跑 record（会白扫全市场 15min+）"
    assert calls == ["backfill"], f"跳过路径只应做轻量回填: {calls}"


def _jobs_func_body(name: str) -> str:
    """按**函数名锚点**从磁盘源切出函数体（不含 docstring）。

    为什么不用 `inspect.getsource`（2026-09-18 单 `20260918-1731-flaky-judge-test`）：
    它靠 `co_firstlineno`（来自**已加载字节码**）定位，再去 `linecache` 读**磁盘文件**——
    一旦两者不同源（源码在会话运行中被改写 / 旧 `.pyc` 被复用），它**静默返回另一个函数的体**
    （不抛错）⇒ 判据**偶发假 FAIL**，且失败信息指向无关代码，极难归因。
    按名字锚定（`ast` 遍历顶层 `FunctionDef`）与行号无关，天然免疫该错位。
    """
    import ast
    from pathlib import Path

    import app.collectors.jobs as jobs

    src = Path(jobs.__file__).read_text(encoding="utf-8")
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            body = node.body
            first = body[0] if body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                body = body[1:]  # 跳过 docstring（其中正当地列出了被排除项）
            chunks = [ast.get_source_segment(src, s) for s in body]
            return "\n".join(c for c in chunks if c)
    # 找不到 ⇒ 必须响亮失败，不得静默返回空串让外侧断言「恰好」通过
    raise AssertionError(f"源文件 {jobs.__file__} 里找不到函数 {name} —— 判据锚点失效")


def test_judge1_count_caliber_is_screener_side():
    """计数口径必须只认选股侧（`screener_*` ∪ `industry`）—— 不得把 morning/tail 算进来。"""
    body = _jobs_func_body("_screener_record_count")
    assert "db.query" in body, f"切出来的不像该函数的体（锚点失效）: {body!r}"
    assert "screener_%" in body and '"industry"' in body, f"口径未只认选股侧: {body!r}"
    for excluded in ("morning", "tail", "microdragon", "build_candidate"):
        assert excluded not in body, f"口径混入了非选股侧类型: {excluded}"


def test_judge1_count_caliber_anchor_has_discriminating_power():
    """反例测试（`v1.8.19①`）：问一个**必然不存在**的函数名 ⇒ 判据必须 FAIL。

    若本用例反而 PASS，说明锚点取源无区分力（"问什么都返回空/返回同一个东西"）⇒ 判据作废。
    """
    with pytest.raises(AssertionError):
        _jobs_func_body("_definitely_not_a_function_xyz")


# ---------------- 判据③：P0-a 前置闸不回退 ----------------
def test_judge3_p0a_gate_still_fails_loudly():
    """窗口张开（kline MAX > indicator MAX）⇒ 仍显式失败；就绪 ⇒ 放行。"""
    from app.services.screener_service import IndicatorNotReady, assert_indicator_ready

    with pytest.raises(IndicatorNotReady) as ei:
        assert_indicator_ready(_SeqSession(["2026-09-16", "2026-09-15"]))
    assert "2026-09-16" in str(ei.value) and "2026-09-15" in str(ei.value), "两个日期必须进报错"

    # indicator 全空：同属未就绪
    with pytest.raises(IndicatorNotReady):
        assert_indicator_ready(_SeqSession(["2026-09-16", None]))

    # 就绪（两值相等，含盘前同停上一交易日）⇒ 放行
    assert assert_indicator_ready(_SeqSession(["2026-09-16", "2026-09-16"])) == (
        "2026-09-16",
        "2026-09-16",
    )
