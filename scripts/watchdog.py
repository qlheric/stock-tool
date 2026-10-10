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
# 🔴 2026-09-14 DSH：后端控制台输出**不再挂 LOG**（watchdog.log 7 小时涨到 ≈60MB 的根因）。
# 旧行为：_launch_service 把后端 stdout/stderr 直接接在 LOG 上 ⇒
#   ① 后端句柄常驻 ⇒ watchdog 每分钟 rename 轮转 LOG 必失败（WinError 32，12×1s 重试噪声）；
#   ② 后端控制台输出（日志双写 + akshare tqdm 进度条）把 LOG 撑爆，实测尾部 3000 行里 80% 是进度条。
# 新行为：走独立文件 CONSOLE_LOG（拉起前若 >5MB 先轮转，此刻旧后端已死、句柄可释放），
#   并给后端置 STOCKTOOL_CONSOLE=0 / STOCKTOOL_TQDM=0（见 backend/app/core/logging.py）⇒
#   控制台只剩 uvicorn 自身启动行与真异常栈，量级 KB 级；watchdog.log 回归「只记 watchdog 事件」。
CONSOLE_LOG = ROOT / "logs" / "backend_console.log"
_CONSOLE_ROTATE_MB = 5
LOCK = ROOT / "logs" / "watchdog.lock"
_LOCK_TTL = 120  # 秒：锁文件超过此时间视为过期（前一个 watchdog 异常退出后仍可拉起）

# --- D7：调度器活性检查 ---
ALIVE = ROOT / "logs" / "scheduler_alive.txt"       # 服务心跳写的活性标记
STALE_SECONDS = 900      # 15 分钟无心跳标记 → 疑似调度器静默停摆（心跳每 5 分钟）
RESTART_MARK = ROOT / "logs" / "watchdog_stall_restart.txt"  # 上次停摆重启时间戳
_COOLDOWN_SECONDS = 1800  # 30 分钟冷却：防误判导致的"杀-启"循环
KILL_PS1 = ROOT / "scripts" / "kill_service_admin.ps1"


def _rotate_logs_quietly() -> None:
    """日志砖头治理（2026-09-12 DSH）：本进程每分钟跑一次，文件一空闲就把大日志轮转掉。"""
    try:
        import subprocess
        subprocess.run(
            [str(ROOT / 'backend' / '.venv' / 'Scripts' / 'python.exe'), '-X', 'utf8',
             str(ROOT / 'scripts' / 'rotate_logs.py')],
            capture_output=True, timeout=30,
        )
    except Exception:
        pass


def _log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8", errors="replace") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [watchdog] {msg}\n")
    except Exception:  # noqa: BLE001
        pass

def _rotate_console_log() -> None:
    """拉起前轮转后端控制台日志（≥5MB 才动）。

    只在拉起前做：此刻旧后端已死或正在死，句柄释放才有机会 rename 成功。
    重试 12×1s —— 旧进程被杀后句柄释放有延迟（同 LOG 的 WinError 32 经验）。
    """
    for _try in range(12):
        try:
            if CONSOLE_LOG.exists() and CONSOLE_LOG.stat().st_size > _CONSOLE_ROTATE_MB * 1024 * 1024:
                dst = CONSOLE_LOG.with_name(
                    CONSOLE_LOG.name + "." + time.strftime("%Y%m%d-%H%M"))
                CONSOLE_LOG.rename(dst)
                _log("rotated %s -> %s (%.1f MB), waited %ds"
                     % (CONSOLE_LOG.name, dst.name, dst.stat().st_size / 1048576, _try))
            break
        except Exception as exc:  # noqa: BLE001
            if _try >= 11:
                _log("rotate %s skipped after 12 tries: %s" % (CONSOLE_LOG.name, exc))
            else:
                time.sleep(1)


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
    """拉起 uvicorn（无窗口）。

    2026-09-14 DSH：stdout/stderr 改挂 CONSOLE_LOG（**不再挂 LOG**），并显式关掉后端
    控制台日志与控制台进度条 —— 见文件头 CONSOLE_LOG 处注释。
    """
    backend = ROOT / "backend"
    py = backend / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        py = backend / ".venv" / "Scripts" / "pythonw.exe"
    if not py.exists():
        _log(f"python not found under {backend / '.venv' / 'Scripts'}")
        return
    _log(f"launching: {py.name} -m uvicorn app.main:app --port 8765 (console -> {CONSOLE_LOG.name})")
    try:
        _rotate_console_log()
        env = os.environ.copy()
        env["STOCKTOOL_CONSOLE"] = "0"  # app 日志不再双写控制台（分类文件已含全部记录）
        env["STOCKTOOL_TQDM"] = "0"     # 静音 akshare 的 tqdm 进度条（占旧日志尾部 80%）
        # ── E3 真样本外切分：**激活**（2026-10-11 DSH 决定；模块 `app/services/oos_split.py`
        #    原文写明「激活与否只由 DSH 决定」，且计划件要求「冻结前先把悬着的事定下来：激活真样本外切分」）
        #    激活后：进化的**参数搜索只用训练段**（已按各线持有期 H 做 purge + embargo），
        #    台账 `holdout_tail` 语义由「窗口尾部 30% 自证」变为**真样本外**（测试段）✓
        #    安全依据（2026-10-11 只读试算，窗口 120 日）：H=1 ⇒ 训练 83/测试 36；H=3 ⇒ 81/36；
        #    H=5 ⇒ 79/36 ⇒ 切分不退化，且训练段远大于 min_samples=10 ⇒ 不会打穿。
        #    回滚：删本行 + 重启服务（或临时置 "0"）⇒ 立即回到「全窗口搜索」的旧行为 ✓
        env["E3_TRUE_OOS_SPLIT"] = "1"
        with CONSOLE_LOG.open("a", encoding="utf-8", errors="replace") as f:
            subprocess.Popen(
                [str(py), "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8765",
                 "--no-access-log"],
                cwd=str(backend),
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=f,
                stderr=subprocess.STDOUT,
                env=env,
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
    # 2026-09-12 DSH：**拉起前先轮转**（此刻旧后端已死、句柄已释放）——
    #   否则新后端会把 stdout 挂在同一个 watchdog.log 上，文件被持续持有、永远轮不动。
    #   重试 12×1s：旧进程被杀后句柄释放有延迟（实测首次直接 rename 会 WinError 32）。
    for _try in range(12):
        try:
            if LOG.exists() and LOG.stat().st_size > 20 * 1024 * 1024:
                dst = LOG.with_name(LOG.name + "." + time.strftime("%Y%m%d-%H%M"))
                LOG.rename(dst)
                _log("rotated %s -> %s (%.1f MB), waited %ds" % (LOG.name, dst.name, dst.stat().st_size / 1048576, _try))
            break
        except Exception as exc:  # noqa: BLE001
            if _try >= 11:
                _log("rotate before spawn skipped after 12 tries: %s" % exc)
            else:
                time.sleep(1)
    _rotate_logs_quietly()
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        _log(f"watchdog error: {exc}")
