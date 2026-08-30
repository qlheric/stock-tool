# -*- coding: utf-8 -*-
"""stock-tool 自愈守护（无窗口版）：检查 8765 端口 + 调度器活性，异常则拉起 uvicorn。

由任务计划用 python.exe（CREATE_NO_WINDOW，无控制台窗口）运行，全程不产生任何窗口，
不影响系统睡眠/黑屏。uvicorn 以 CREATE_NO_WINDOW 拉起，同样无窗口。

防并发：任务计划有「开机触发 + 每 1 分钟」两个触发器，可能同时运行多个 watchdog
实例。用互斥锁保证同时只有一个 watchdog 执行拉起动作，避免多个 uvicorn 实例
同时启动（多实例会同时跑启动自愈补拉 → 竞争 SQLite 锁 → HTTP 卡死）。

D7 调度器活性检查（2026-08-29，防 8-28 静默停摆重演）：
- 服务心跳作业（job_heartbeat，每 5 分钟）开始时写 logs/scheduler_alive.txt 活性标记，
  服务启动时也会写一次（app/main.py lifespan）。
- 若端口正常但活性标记过期（STALE_SECONDS 未更新）→ 判定"进程活着+端口正常但
  调度器已停摆"→ 杀 uvicorn（复用 scripts/kill_service_admin.ps1，只匹配 uvicorn
  命令行，不误伤其他 python 进程）→ 重新拉起。
- 冷却机制（COOLDOWN_SECONDS）：距上次因停摆重启不足冷却期则跳过重启，防止
  标记机制本身故障时陷入"杀-启-杀"循环；睡眠唤醒后最多重启一次，无抖动。
"""
import os
import socket
import subprocess
import time
from pathlib import Path

ROOT = Path(r"G:\workagent1\stock-tool")
LOG = ROOT / "logs" / "watchdog.log"
LOCK = ROOT / "logs" / "watchdog.lock"
_LOCK_TTL = 120  # 秒：锁文件超过此时间视为过期（前一个 watchdog 异常退出后仍可拉起）

# --- D7：调度器活性检查 ---
ALIVE = ROOT / "logs" / "scheduler_alive.txt"       # 服务心跳写的活性标记
STALE_SECONDS = 900      # 15 分钟无心跳标记 → 疑似调度器静默停摆（心跳每 5 分钟）
RESTART_MARK = ROOT / "logs" / "watchdog_stall_restart.txt"  # 上次停摆重启时间戳
_COOLDOWN_SECONDS = 1800  # 30 分钟冷却：防误判导致的"杀-启"循环
KILL_PS1 = ROOT / "scripts" / "kill_service_admin.ps1"


def _log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8", errors="replace") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [watchdog] {msg}\n")
    except Exception:  # noqa: BLE001
        pass


def _acquire_lock() -> bool:
    """互斥锁：同一时间只允许一个 watchdog 执行拉起动作（120 秒自动过期）。"""
    try:
        fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        try:
            if time.time() - LOCK.stat().st_mtime > _LOCK_TTL:
                LOCK.unlink(missing_ok=True)
                return _acquire_lock()
        except OSError:
            pass
        return False


def _release_lock() -> None:
    try:
        LOCK.unlink(missing_ok=True)
    except OSError:
        pass


def _port_open(port: int = 8765) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1.0)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _alive_fresh() -> bool:
    """活性标记是否新鲜（D7）。标记缺失视作不新鲜。"""
    try:
        if not ALIVE.exists():
            return False
        return (time.time() - ALIVE.stat().st_mtime) <= STALE_SECONDS
    except OSError:
        return False


def _restart_cooldown_ok() -> bool:
    """停摆重启冷却：距上次停摆重启超过冷却期才允许再次重启（防循环）。"""
    try:
        if not RESTART_MARK.exists():
            return True
        return (time.time() - RESTART_MARK.stat().st_mtime) > _COOLDOWN_SECONDS
    except OSError:
        return True


def _mark_stall_restart() -> None:
    try:
        RESTART_MARK.write_text(
            time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8"
        )
    except OSError:
        pass


def _kill_service() -> bool:
    """杀 uvicorn 服务进程：复用 kill_service_admin.ps1（只匹配命令行含 uvicorn 的
    python 进程，不误伤其他 python）。watchdog 以 SYSTEM 运行，无需额外提权。"""
    try:
        subprocess.run(
            [
                "powershell", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-File", str(KILL_PS1),
            ],
            timeout=30,
            capture_output=True,
            text=True,
        )
        return True
    except Exception as exc:  # noqa: BLE001
        _log(f"kill service failed: {exc}")
        return False


def _launch_service() -> None:
    """拉起 uvicorn（无窗口）。"""
    backend = ROOT / "backend"
    py = backend / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = backend / ".venv" / "Scripts" / "pythonw.exe"
    if not py.exists():
        _log(f"python not found under {backend / '.venv' / 'Scripts'}")
        return
    _log(f"launching: {py.name} -m uvicorn app.main:app --port 8765")
    try:
        with LOG.open("a", encoding="utf-8", errors="replace") as f:
            subprocess.Popen(
                [str(py), "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8765",
                 "--no-access-log"],
                cwd=str(backend),
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=f,
                stderr=subprocess.STDOUT,
            )
    except Exception as exc:  # noqa: BLE001
        _log(f"launch failed: {exc}")


def _handle_stall() -> None:
    """D7：端口正常但活性标记过期 → 疑似调度器静默停摆 → 重启服务。"""
    age = "missing"
    try:
        age = f"{int(time.time() - ALIVE.stat().st_mtime)}s"
    except OSError:
        pass
    if not _restart_cooldown_ok():
        _log(f"alive marker stale ({age}) but in restart cooldown, skip")
        return
    _log(f"scheduler alive marker stale ({age}), suspect stall; restarting service...")
    _mark_stall_restart()
    _kill_service()
    time.sleep(3)  # 等端口完全释放，避免新实例 bind 失败
    if not _port_open():
        _launch_service()


def main() -> None:
    if _port_open():
        # 端口正常 → 只做调度器活性检查（D7），不拉起
        if not _alive_fresh():
            _handle_stall()
        return
    if not _acquire_lock():
        return  # 另一个 watchdog 正在执行拉起动作
    try:
        if _port_open():  # 双检：等待锁期间可能已被拉起
            return
        _log("port 8765 down, starting uvicorn...")
        _launch_service()
    finally:
        _release_lock()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        _log(f"watchdog error: {exc}")
