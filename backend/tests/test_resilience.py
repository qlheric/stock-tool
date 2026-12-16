"""任务19 运维韧性加固测试：①补拉锁 pid 探活 ②尾盘宝空结果不锁盘 ③重试熔断。

纯函数/内存测试，不连库、不碰生产锁文件（① 用 tmp_path 写临时锁文件、
② monkeypatch _tail_cache_path 指向 tmp_path、③ monkeypatch 重置熔断器状态）。
"""
import itertools

import pytest

from app.collectors import base
from app.services import fetch_service, tail_service


@pytest.fixture(autouse=True)
def _fresh_circuits(monkeypatch):
    """每个用例一份全新的"按数据源"熔断注册表，模块级窗口不跨用例串味。"""
    monkeypatch.setattr(base, "_circuits", {})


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


def test_circuit_isolated_per_source(monkeypatch):
    """单源故障不得牵连其它源（2026-09-11 事故核心诉求）。

    事故现场：新浪分钟线连续失败打开**全局**熔断 → 当时正常的腾讯快照源（5560 只可用）
    也被一起挡掉，首页全盘「数据源失败」。改造后每个源各自计数、各自冷却，
    坏源熔断冷却期内好源照常可用。
    """
    monkeypatch.setattr(base, "_CIRCUIT_THRESHOLD", 3)
    monkeypatch.setattr(base, "_CIRCUIT_COOLDOWN", 60.0)
    monkeypatch.setattr(base.time, "sleep", lambda _s: None)

    @base.retry(max_tries=1)
    def sina_minute():
        raise ConnectionError("新浪分钟线断网")

    @base.retry(max_tries=1)
    def tencent_quote():
        return "ok"

    for _ in range(2):  # 未达阈值：照旧抛真实网络异常
        with pytest.raises(ConnectionError):
            sina_minute()
    with pytest.raises(base.CircuitOpenError):  # 第 3 次达阈值 → 坏源自己熔断
        sina_minute()
    with pytest.raises(base.CircuitOpenError):  # 冷却期内该源快速失败
        sina_minute()

    assert tencent_quote() == "ok"  # 关键断言：另一数据源不受影响


def test_global_fast_fail_when_many_sources_down(monkeypatch):
    """全网故障（≥3 个**不同适配器**同时熔断）→ 全局快速失败，防止重试风暴。

    全局闸门按适配器模块去重计数：同一上游的多个方法一起熔断只算 1 个适配器，
    所以上一条用例的单源熔断不会误触发全局闸门。
    """
    monkeypatch.setattr(base, "_CIRCUIT_THRESHOLD", 1)
    monkeypatch.setattr(base, "_GLOBAL_TRIP_SOURCES", 3)
    monkeypatch.setattr(base.time, "sleep", lambda _s: None)

    n = itertools.count()  # 伪造 3 个不同适配器 + 1 个健康适配器
    monkeypatch.setattr(
        base, "_source_key", lambda fn: f"app.collectors.adapter{next(n)}.{fn.__name__}"
    )

    @base.retry(max_tries=1)
    def down_a():
        raise ConnectionError("断网")

    @base.retry(max_tries=1)
    def down_b():
        raise ConnectionError("断网")

    @base.retry(max_tries=1)
    def down_c():
        raise ConnectionError("断网")

    @base.retry(max_tries=1)
    def healthy():
        return "ok"

    for fn in (down_a, down_b, down_c):  # 3 个适配器相继熔断 → 达全局阈值
        with pytest.raises((ConnectionError, base.CircuitOpenError)):
            fn()

    with pytest.raises(base.CircuitOpenError):  # 全局闸门接管：健康源也被快速失败
        healthy()

# ---------- ①-b 2026-12-16：OpenProcess 成功 ≠ 进程活着（zombie 句柄）----------


def test_pid_alive_false_for_exited_child():
    """回归：已退出但 Popen 句柄仍被持有的子进程，_pid_alive 必须判死（Windows）。

    事故：旧进程 54056 已退出，watchdog 的 Popen 句柄未释放 ⇒ OpenProcess 仍成功 ⇒
    _pid_alive=True ⇒ 心跳 4 次把残留锁当「被占用」跳过补拉，今日 K 线只写了 2685 行。
    """
    import os
    import subprocess
    import sys

    if os.name != "nt":
        pytest.skip("Windows 专属：OpenProcess 的 zombie 语义")
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        proc.wait(timeout=30)
        # 此时 Popen 对象仍持有进程句柄（未 del）——修复前这里会是 True
        assert fetch_service._pid_alive(proc.pid) is False
    finally:
        proc.wait(timeout=30)


def test_pid_alive_true_for_running_child():
    """活着的子进程仍判活（不能为了修 zombie 把活的误判死）。"""
    import os
    import subprocess
    import sys

    if os.name != "nt":
        pytest.skip("Windows 专属")
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert fetch_service._pid_alive(proc.pid) is True
    finally:
        proc.kill()
        proc.wait(timeout=10)
