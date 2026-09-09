"""任务19 运维韧性加固测试：①补拉锁 pid 探活 ②尾盘宝空结果不锁盘 ③重试熔断。

纯函数/内存测试，不连库、不碰生产锁文件（① 用 tmp_path 写临时锁文件、
② monkeypatch _tail_cache_path 指向 tmp_path、③ monkeypatch 重置熔断器状态）。
"""
import pytest

from app.collectors import base
from app.services import fetch_service, tail_service


# ---------- ① 补拉锁 pid 探活 ----------

def test_lock_owner_alive(tmp_path, monkeypatch):
    """锁内 pid 存活 → 判定存活（不清理）。monkeypatch 探活函数，不碰真实 pid。"""
    lock = tmp_path / "kline_fetch.lock"
    lock.write_text("12345", encoding="utf-8")
    monkeypatch.setattr(fetch_service, "_pid_alive", lambda pid: True)
    assert fetch_service._lock_owner_dead(lock) is False


def test_lock_owner_dead(tmp_path, monkeypatch):
    """锁内 pid 进程已死 → 判定死亡（可清理）。monkeypatch 探活函数，不碰真实 pid。"""
    lock = tmp_path / "kline_fetch.lock"
    lock.write_text("12345", encoding="utf-8")
    monkeypatch.setattr(fetch_service, "_pid_alive", lambda pid: False)
    assert fetch_service._lock_owner_dead(lock) is True


def test_lock_owner_dead_bad_pid(tmp_path):
    """锁内容损坏/空 → 视为死锁可清理（避免残留锁永久卡死）。"""
    lock = tmp_path / "kline_fetch.lock"
    lock.write_text("not-a-pid", encoding="utf-8")
    assert fetch_service._lock_owner_dead(lock) is True


# ---------- ② 尾盘宝空结果不锁盘 ----------

def test_save_locked_skips_empty(tmp_path, monkeypatch):
    """空结果不落锁（数据源正常+筛选后 0 只）：当天可重新生成。"""
    monkeypatch.setattr(
        tail_service, "_tail_cache_path",
        lambda today: tmp_path / f"tail_{today}.json",
    )
    tail_service._save_locked_result("2026-09-07", {"date": "2026-09-07", "results": []})
    assert not (tmp_path / "tail_2026-09-07.json").exists()


def test_save_locked_writes_nonempty(tmp_path, monkeypatch):
    """非空结果正常落锁。"""
    monkeypatch.setattr(
        tail_service, "_tail_cache_path",
        lambda today: tmp_path / f"tail_{today}.json",
    )
    tail_service._save_locked_result(
        "2026-09-07", {"date": "2026-09-07", "results": [{"ts_code": "000001.SZ"}]}
    )
    assert (tmp_path / "tail_2026-09-07.json").exists()


# ---------- ③ 重试熔断 ----------

def test_retry_circuit_opens(monkeypatch):
    """连续失败达阈值 → 熔断打开，后续调用直接 CircuitOpenError 快速失败、不再进函数体。"""
    monkeypatch.setattr(base, "_CIRCUIT_THRESHOLD", 3)
    monkeypatch.setattr(base, "_CIRCUIT_COOLDOWN", 60.0)
    monkeypatch.setattr(base, "_circuit", {"failures": 0, "open_until": 0.0})
    monkeypatch.setattr(base.time, "sleep", lambda _s: None)

    calls = {"n": 0}

    @base.retry(max_tries=1)
    def down():
        calls["n"] += 1
        raise ConnectionError("断网")

    for _ in range(2):  # 前 2 次失败，未达阈值 3
        with pytest.raises(ConnectionError):
            down()
    with pytest.raises(base.CircuitOpenError):  # 第 3 次失败触发熔断
        down()
    with pytest.raises(base.CircuitOpenError):  # 第 4 次：熔断已开，快速失败不再调函数
        down()
    assert calls["n"] == 3


def test_retry_success_resets_circuit(monkeypatch):
    """成功调用清零熔断计数（网络恢复后自动关闭）。"""
    monkeypatch.setattr(base, "_CIRCUIT_THRESHOLD", 3)
    monkeypatch.setattr(base, "_circuit", {"failures": 2, "open_until": 0.0})

    @base.retry(max_tries=1)
    def ok():
        return "ok"

    assert ok() == "ok"
    assert base._circuit["failures"] == 0
