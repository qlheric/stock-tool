"""赚钱效应闸门分层判定测试（2026-08-31 修复"早盘永远当日数据未产生"）。"""
import datetime as dt

import app.core.database as cdb
import app.services.emotion_service as es
from app.services.money_effect_gate import get_market_gate, money_effect_gate


def test_pure_gate_thresholds():
    assert money_effect_gate(2.0)["gate"] == "green"
    assert money_effect_gate(0.5)["gate"] == "yellow"
    assert money_effect_gate(-1.0)["gate"] == "red"
    assert money_effect_gate(None)["gate"] == "yellow"  # 无数据保守


def _patch_calc(monkeypatch, prev_avg):
    """打桩 emotion_service.calc_emotion（get_market_gate 内部 local import 自此模块）。"""

    def _fake_calc(trade_date=None):
        return {"trade_date": trade_date, "prev_limit_up_avg_pct": prev_avg, "emotion_score": 70 if prev_avg else None}

    monkeypatch.setattr(es, "calc_emotion", _fake_calc)


def _patch_db(monkeypatch, row=None):
    """打桩 app.core.database.SessionLocal（局部导入源头），返回 EmotionDaily 查询结果。"""

    class _Result:
        def scalars(self):
            class _S:
                def first(self):
                    return row

            return _S()

    class _FakeDB:
        def execute(self, *a, **k):
            return _Result()

        def close(self):
            pass

    monkeypatch.setattr(cdb, "SessionLocal", lambda: _FakeDB())


def test_live_gate_when_today_data_ready(monkeypatch):
    """当日实时情绪有 prev_limit_up_avg_pct → 实时闸门（非参考）。"""
    today = dt.date.today().isoformat()
    _patch_calc(monkeypatch, prev_avg=2.5)
    g = get_market_gate()
    assert g["gate"] == "green"
    assert g["is_pending"] is False
    assert g["is_reference"] is False
    assert g["data_date"] == today


def test_reference_gate_when_today_not_ready(monkeypatch):
    """当日无数据 → 用 emotion_daily 最近快照做参考闸门（明确标注 is_reference）。"""
    _patch_calc(monkeypatch, prev_avg=None)

    class _FakeRow:
        trade_date = "2026-08-28"
        prev_limit_up_avg_pct = -1.2
        emotion_phase = "退潮"

    _patch_db(monkeypatch, row=_FakeRow())

    g = get_market_gate()
    assert g["gate"] == "red"
    assert g["is_reference"] is True
    assert g["data_date"] == "2026-08-28"
    # 豆包方案A：label=状态+参考标记（短日期），advice 干净，note 告知切换时间
    assert "亏钱效应" in g["label"] and "参考" in g["label"]
    assert "参考（8/28）" in g["label"]
    assert "9:30" in g["reference_note"]
    assert g["advice"].startswith("昨日涨停今日均跌")  # 不再拼接参考声明


def test_pending_when_no_data_at_all(monkeypatch):
    """当日无数据 + emotion_daily 无快照 → pending 保守。"""
    _patch_calc(monkeypatch, prev_avg=None)
    _patch_db(monkeypatch, row=None)

    g = get_market_gate()
    assert g["gate"] == "pending"
    assert g["is_pending"] is True
