"""能红断言：库内固化输入**缺** `活跃度` 键时，复算输出必须是 None，不许冒充 0.0。

背景（2026-10-03 DSH 单）：
`_stored_activity` 返回的五元组**滤掉了值为 None 的键**（emotion_service.py:521）⇒ 库内
`activity` 列为 NULL 的行，返回的 dict 里**没有** `"活跃度"`。此时 `calc_emotion` 原本写
`activity.get("活跃度", 0)` ⇒ 复算输出 0.0，落库即"0% 活跃度 = 极端冰点"的假读数
（实测生产库 8 个对齐日全中）。修法：缺省取 None。

红/绿判据：
  · 绿（现码）：缺键 -> None ✔
  · 红（把 `.get("活跃度")` 改回 `.get("活跃度", 0)`）-> 断言失败，实得 0

`test_activity_value_present_is_kept` 是**阳性对照**：防「一律返回 None」的假绿。
"""
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.emotion import EmotionDaily
from app.services import emotion_service as es

# 库内固化输入的「activity 为 NULL」形状：五元组在，但**没有** 活跃度 键
_STORED_NO_ACT = {"涨停": 48, "跌停": 14, "上涨": 1457, "下跌": 3967}
_STORED_WITH_ACT = {**_STORED_NO_ACT, "活跃度": 44.6}


def _a_trade_date() -> str:
    """取测试库里一个真实交易日（保证 calc_emotion 其余取数路径有数据可算）。"""
    db = SessionLocal()
    try:
        d = db.execute(
            select(EmotionDaily.trade_date).order_by(EmotionDaily.trade_date.desc())
        ).scalars().first()
    finally:
        db.close()
    assert d, "测试库 emotion_daily 为空，无法构造用例"
    return str(d)[:10]


def test_activity_key_missing_yields_none(monkeypatch):
    """缺 `活跃度` 键（= 库内 activity 列为 NULL）⇒ 输出 None，不是 0.0。"""
    monkeypatch.setattr(
        es, "_stored_activity", lambda _db, _d: (dict(_STORED_NO_ACT), "db")
    )
    r = es.calc_emotion(_a_trade_date())
    assert "error" not in r, f"复算失败: {r.get('error')}"
    assert r["activity"] is None, (
        f"缺 活跃度 键时 activity 应为 None（宁缺毋滥），实得 {r['activity']!r}"
        "  —— 0.0 会被下游读成『0% 活跃度 = 极端冰点』的假读数"
    )


def test_activity_value_present_is_kept(monkeypatch):
    """阳性对照：`活跃度` 键在 ⇒ 原值必须原样保留（防一律 None 的假绿）。"""
    monkeypatch.setattr(
        es, "_stored_activity", lambda _db, _d: (dict(_STORED_WITH_ACT), "db")
    )
    r = es.calc_emotion(_a_trade_date())
    assert "error" not in r, f"复算失败: {r.get('error')}"
    assert r["activity"] == 44.6, f"活跃度原值应为 44.6，实得 {r['activity']!r}"


# ---- 2026-10-03 追加：`活跃度` 为**空串**（乐咕实时源取数不全）同样不得冒充 0.0 ----
# 空串的真实来源是 live 路径 `_get_activity` 返回的 `row["value"]`（库内 activity 是
# Float 列，存不下空串），故本组用例强制走 live 路径而不是 monkeypatch `_stored_activity`。
_LIVE_EMPTY = {"涨停": 48, "跌停": 14, "上涨": 1457, "下跌": 3967, "活跃度": ""}
_LIVE_PCT = {**_LIVE_EMPTY, "活跃度": "44.6%"}


def _force_live(monkeypatch, payload: dict) -> None:
    """无库内固化值 ⇒ 落到 `_get_activity`（空串由此进入 `activity_pct`）。"""
    monkeypatch.setattr(es, "_stored_activity", lambda _db, _d: ({}, ""))
    monkeypatch.setattr(es, "_get_activity", lambda _d=None: dict(payload))


def test_activity_empty_string_yields_none(monkeypatch):
    """`活跃度` 为空串 ⇒ 输出 None，不许 `float('' or 0)` 写成 0.0。"""
    _force_live(monkeypatch, _LIVE_EMPTY)
    r = es.calc_emotion(_a_trade_date())
    assert "error" not in r, f"复算失败: {r.get('error')}"
    assert r["activity"] is None, (
        f"活跃度为空串时应为 None（宁缺毋滥），实得 {r['activity']!r}"
        "  —— 0.0 会被下游读成『0% 活跃度 = 极端冰点』的假读数"
    )


def test_activity_string_percent_is_parsed(monkeypatch):
    """阳性对照：`活跃度` 为 '44.6%' ⇒ 仍须解析成 44.6（防一律返回 None 的假绿）。"""
    _force_live(monkeypatch, _LIVE_PCT)
    r = es.calc_emotion(_a_trade_date())
    assert "error" not in r, f"复算失败: {r.get('error')}"
    assert r["activity"] == 44.6, f"活跃度 '44.6%' 应解析为 44.6，实得 {r['activity']!r}"
