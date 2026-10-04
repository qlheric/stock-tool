"""能红断言：乐咕快照的「统计日期」与行标签日**不同源**时，必须拒用 + 拒落库。

背景（DSH 裁定 `20261004-0255` §一.1，r512）：
生产库 `emotion_daily` 08-14/08-17/08-18/08-24/09-01 五行是**错位行**——行标签日是 X，
落进去的却是**另一个交易日**的乐咕实时快照。原守卫 `trade_date < today ⇒ 不落库`
**不覆盖该形状**（错位行走的是"今日"路径，`td >= today` 成立，堂而皇之通过）。
乐咕快照自带「统计日期」= 该快照实际属于哪个交易日 ⇒ 这是判同源的唯一依据。

两道闸：
  · 层 1 **堵源**（`calc_emotion`）：快照日 ≠ 标注日 ⇒ 拒用快照，乐咕三列留 `None`；
  · 层 2 **落库闸**（`save_emotion_if_ready`）：`legu_snapshot_date` ≠ `trade_date` ⇒ 不落库。

红/绿判据（阳性对照 = 必红那件）：
  · 红（抽掉任一闸）-> 对应用例断言失败（层 1 实得 1457 而非 None；层 2 实得 True 且写库）
  · 绿（现码）-> 全通过

每闸各配**阴性对照**（防"一律拒"的假绿）：
  · 层 1：快照日 == 标注日 ⇒ 五元组原值必须原样保留；
  · 层 2：快照日 == 行日／**无该键**（库内固化输入、显式历史日等旧路径）⇒ 照常落库。
"""
from datetime import date

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.emotion import EmotionDaily
from app.services import emotion_service as es

_TODAY = date.today().isoformat()
_OTHER_DAY = "2026-08-18"  # 与今日必定不同的一个历史交易日


# ---------- 层 2：落库闸（`save_emotion_if_ready`）----------

def _recorder(monkeypatch):
    """把唯一写库实现换成记录器 ⇒ 断言"是否落库"而不真写库。"""
    calls: list[dict] = []
    monkeypatch.setattr(es, "save_emotion", lambda r: calls.append(dict(r)))
    return calls


def test_mismatched_snapshot_is_refused(monkeypatch):
    """【阳性对照 · 必红】快照日(08-18) != 行标签日(今日) ⇒ 拒落库、返回 False、不写库。"""
    calls = _recorder(monkeypatch)
    ok = es.save_emotion_if_ready(
        {"trade_date": _TODAY, "legu_snapshot_date": _OTHER_DAY, "emotion_score": 50.0}
    )
    assert ok is False, (
        "快照日与行标签日不同源时必须拒落库（宁缺毋滥），实得 True"
        " —— 这正是 08-14/08-17/08-18/08-24/09-01 错位行的成因"
    )
    assert calls == [], f"被拒的行**不得**调用 save_emotion，实得 {len(calls)} 次"


def test_same_day_snapshot_is_written(monkeypatch):
    """【阴性对照】快照日 == 行标签日 ⇒ 照常落库、返回 True（防"一律拒"的假绿）。"""
    calls = _recorder(monkeypatch)
    ok = es.save_emotion_if_ready(
        {"trade_date": _TODAY, "legu_snapshot_date": _TODAY, "emotion_score": 50.0}
    )
    assert ok is True, "同源快照日不应被误拒"
    assert len(calls) == 1, f"同源行应恰好落库 1 次，实得 {len(calls)} 次"


def test_missing_snapshot_key_does_not_false_kill(monkeypatch):
    """【阴性对照】无 `legu_snapshot_date` 键（库内固化输入/显式历史日等旧路径）⇒ 不误杀。"""
    calls = _recorder(monkeypatch)
    ok = es.save_emotion_if_ready({"trade_date": _TODAY, "emotion_score": 50.0})
    assert ok is True, "缺该键的旧路径不得被新闸误杀"
    assert len(calls) == 1, f"旧路径应恰好落库 1 次，实得 {len(calls)} 次"


def test_snapshot_date_with_time_suffix_is_compared_by_day(monkeypatch):
    """【边界】快照日带时刻（`'<今日> 15:00:00'`）⇒ 按**日**比较，不得误拒。"""
    calls = _recorder(monkeypatch)
    ok = es.save_emotion_if_ready(
        {"trade_date": _TODAY, "legu_snapshot_date": f"{_TODAY} 15:00:00"}
    )
    assert ok is True, "带时刻的同日快照应视作同日（乐咕原样返回 'YYYY-MM-DD HH:MM:SS'）"
    assert len(calls) == 1


# ---------- 层 1：堵源（`calc_emotion` 拒用错位快照）----------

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


def _force_live(monkeypatch, trade_date: str, snapshot_date: str) -> None:
    """无库内固化值 ⇒ 落到 `_get_activity`；其返回的快照自带「统计日期」。"""
    payload = {
        "涨停": 48, "跌停": 14, "上涨": 1457, "下跌": 3967,
        "活跃度": "44.6%", "统计日期": f"{snapshot_date} 15:00:00",
    }
    monkeypatch.setattr(es, "_stored_activity", lambda _db, _d: ({}, ""))
    monkeypatch.setattr(es, "_get_activity", lambda _d=None: dict(payload))


def test_calc_refuses_mismatched_snapshot(monkeypatch):
    """【阳性对照 · 必红】快照日 != 标注日 ⇒ 拒用快照：乐咕列留 None，快照日透传。"""
    td = _a_trade_date()
    _force_live(monkeypatch, td, _OTHER_DAY if _OTHER_DAY != td else "2026-01-05")
    r = es.calc_emotion(td)
    assert "error" not in r, f"复算失败: {r.get('error')}"
    assert r["activity"] is None, (
        f"错位快照必须拒用（活跃度应 None），实得 {r['activity']!r}"
        " —— 拿 08-18 的值写进别的日子就是造假"
    )
    assert r["up_count"] is None and r["down_count"] is None, (
        f"错位快照的涨跌家数同样不得采用，实得 up={r['up_count']!r} down={r['down_count']!r}"
    )
    assert r["legu_snapshot_date"] == _OTHER_DAY, (
        f"被拒的快照日必须透传给落库闸，实得 {r['legu_snapshot_date']!r}"
    )


def test_calc_keeps_same_day_snapshot(monkeypatch):
    """【阴性对照】快照日 == 标注日 ⇒ 五元组原值原样保留（防"一律拒用"的假绿）。"""
    td = _a_trade_date()
    _force_live(monkeypatch, td, td)
    r = es.calc_emotion(td)
    assert "error" not in r, f"复算失败: {r.get('error')}"
    assert r["up_count"] == 1457 and r["down_count"] == 3967, (
        f"同源快照必须采用，实得 up={r['up_count']!r} down={r['down_count']!r}"
    )
    assert r["activity"] == 44.6, f"同源快照活跃度应为 44.6，实得 {r['activity']!r}"
    assert r["legu_snapshot_date"] == td


def test_stored_activity_path_has_no_snapshot_date(monkeypatch):
    """【阴性对照】库内固化输入路径（无「统计日期」键）⇒ 透传 None，闸为空操作。"""
    td = _a_trade_date()
    monkeypatch.setattr(
        es, "_stored_activity",
        lambda _db, _d: ({"涨停": 48, "跌停": 14, "上涨": 1457, "下跌": 3967}, "db"),
    )
    r = es.calc_emotion(td)
    assert "error" not in r, f"复算失败: {r.get('error')}"
    assert r["up_count"] == 1457, "库内固化路径不受新闸影响"
    assert r["legu_snapshot_date"] is None, (
        f"库内固化输入无快照日 ⇒ 应为 None（闸空操作），实得 {r['legu_snapshot_date']!r}"
    )
