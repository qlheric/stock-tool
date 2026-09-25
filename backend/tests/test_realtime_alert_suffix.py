"""秒级预警 P0 回归（2026-09-23）：ts_code 后缀致适配器**静默**返回 0 条。

事故（派单 `20260923-1325-dsh-claude-alert-silent-failure-p0`）：
`check_realtime_alerts` 把白名单里的 `300324.SZ` **原样**传给腾讯适配器，
而适配器 docstring 明写只认「6 位裸码 or sh/sz/bj 前缀」⇒ `normalize_code` 归一化成
`sz300324.sz` ⇒ 腾讯返回 0 条 ⇒ `qmap` 空 ⇒ 循环全体 `continue` ⇒ **`triggered` 恒为 0**。

⚠ 真正的病是「静默」：适配器**返回空列表而不抛异常** ⇒ 服务里的 `except` 不触发
⇒ 不落任何警告、日志全绿 —— 功能自上线起从未生效却无人知晓（09-23 `301234.SZ`
实际跌破止损 123.41 ≤ 125.77，预警被吞）。

本文件的假适配器**忠实复刻真件口径**（不认 `.` 后缀），故：
  · 回归项断言「服务传给适配器的必须是裸码」——把去后缀那行删掉，该项即红；
  · 阳性对照断言「假适配器对全形返回 `[]`」——证明上一条断言**具备区分力**（不是恒真）。
"""
from __future__ import annotations

import pytest

from sqlalchemy import delete

from app.collectors import tencent_quote_adapter as QA
from app.core.database import SessionLocal
from app.models.alert import AlertRecord
from app.services import realtime_alert_service as R


class _FakeQt:
    """假适配器：口径与真件一致 —— **不认 `.SZ/.SH/.BJ` 后缀**（传全形 ⇒ 该条不返回）。"""

    seen: list[list[str]] = []
    force_empty: bool = False

    def __init__(self, *a, **k):
        pass

    def get_quotes(self, codes):
        _FakeQt.seen.append(list(codes))
        if _FakeQt.force_empty:
            return []
        return [
            {"symbol": c, "name": "测试股", "close": 1.0, "pct_chg": -9.0, "time": "t"}
            for c in codes
            if "." not in c
        ]


@pytest.fixture(autouse=True)
def _fake_qt(monkeypatch):
    """服务内部是**函数内 import** ⇒ 必须打在适配器模块属性上才生效。"""
    _FakeQt.seen = []
    _FakeQt.force_empty = False
    monkeypatch.setattr(QA, "TencentQuoteAdapter", _FakeQt)
    yield


def _run(monkeypatch, codes, stops):
    """跑真实 check_realtime_alerts，只把白名单换成给定值（其余全真）。"""
    monkeypatch.setattr(
        R, "build_watchlist",
        lambda db=None: {"codes": codes, "stops": stops, "sources": {}},
    )
    db = SessionLocal()
    try:
        # 测试库是**持久化**的（`data/stock_tool_test.db`），而落库是「当日幂等」
        # ⇒ 上一轮留下的 `[实时止损]` 记录会让本轮的 written 变 0（假红）。
        # 故先清掉该类记录，保证本测试可重复跑。
        db.execute(delete(AlertRecord).where(AlertRecord.content.like("[实时止损]%")))
        db.commit()
        return R.check_realtime_alerts(push=False, db=db)
    finally:
        db.close()


def test_ts_code_suffix_stripped_before_adapter(monkeypatch):
    """回归项：ts_code 全形 ⇒ 传给适配器的必须是裸码，且止损判定要真命中。"""
    r = _run(monkeypatch, ["300324.SZ"], {"300324.SZ": 2.0})  # 现价 1.0 ≤ 止损 2.0 ⇒ 必触发

    assert _FakeQt.seen == [["300324"]], f"适配器收到的应是裸码，实收 {_FakeQt.seen}"
    assert r["checked"] == 1
    assert r["triggered"] == 1, "去后缀后必须能取到价并命中（旧行为此处置 0）"
    assert r["written"] == 1


def test_positive_control_full_form_yields_zero():
    """阳性对照：假适配器对全形确实返回 0 条 ⇒ 证明上一条断言可红、不是恒真。"""
    assert _FakeQt().get_quotes(["300324.SZ"]) == []
    assert _FakeQt().get_quotes(["300324"]) != []


def test_dot_suffixed_all_markets_covered(monkeypatch):
    """三市场全形（BJ/SZ/SH）都要能取到价 —— 北交所不因去后缀而丢。"""
    codes = ["920227.BJ", "301234.SZ", "688781.SH"]
    r = _run(monkeypatch, codes, {c: 2.0 for c in codes})
    assert r["triggered"] == 3
    assert _FakeQt.seen == [["920227", "301234", "688781"]]


def test_empty_quote_response_leaves_trace(monkeypatch):
    """留痕（治根项）：适配器返回空时必须留 note，不得再"绿着漏报"。"""
    _FakeQt.force_empty = True
    r = _run(monkeypatch, ["300324.SZ"], {"300324.SZ": 2.0})
    assert r["triggered"] == 0
    assert "行情返回空" in (r.get("note") or ""), f"缺留痕 note，实收 {r!r}"
