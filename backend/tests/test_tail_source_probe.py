"""任务15① 尾盘宝数据源健康预检测试。

验证 _probe_spot：快照源探活失败时延迟重试（不真 sleep），恢复后继续；
重试耗尽仍空则返回空列表（调用方据此判定"数据源故障"而非"市场无票"）。
"""
from app.services import tail_service


def _mk_spot(n: int) -> list[dict]:
    return [{"symbol": f"{600000 + i:06d}", "name": f"测试{i}"} for i in range(n)]


def test_probe_spot_recovers(monkeypatch):
    """第一次探活空，第二次恢复正常 → 返回正常列表，只重试 1 次。"""
    calls = {"n": 0}

    def fake_fetch():
        calls["n"] += 1
        return [] if calls["n"] == 1 else _mk_spot(tail_service.SPOT_MIN_COUNT)

    monkeypatch.setattr(tail_service, "_fetch_spot", fake_fetch)
    monkeypatch.setattr("time.sleep", lambda _s: None)

    spot = tail_service._probe_spot()
    assert len(spot) == tail_service.SPOT_MIN_COUNT
    assert calls["n"] == 2


def test_probe_spot_retries_then_empty(monkeypatch):
    """持续空 → 重试 SPOT_PROBE_RETRY 次后返回空，共调用 1+RETRY 次。"""
    calls = {"n": 0}

    def fake_fetch():
        calls["n"] += 1
        return []

    monkeypatch.setattr(tail_service, "_fetch_spot", fake_fetch)
    monkeypatch.setattr("time.sleep", lambda _s: None)

    spot = tail_service._probe_spot()
    assert spot == []
    assert calls["n"] == 1 + tail_service.SPOT_PROBE_RETRY


def test_notify_source_down_idempotent(monkeypatch):
    """数据源故障告警幂等：同一天只推一次，第二次调用不重推。"""
    import app.collectors.jobs as jobs

    calls = {"n": 0}

    def fake_notify(title, content):
        calls["n"] += 1

    monkeypatch.setattr(jobs, "_notify_agent", fake_notify)
    monkeypatch.setattr(tail_service, "_tail_source_alerted_date", None)

    tail_service._notify_tail_source_down()
    tail_service._notify_tail_source_down()
    assert calls["n"] == 1
