# -*- coding: utf-8 -*-
"""信号陷阱（9-08 实验 C）：注册 signal + console handler + 心跳，抓 8765 杀手现行。
用法：venv python -X utf8 signal_trap.py（后台长驻）
输出：logs/signal_trap.log（心跳每 2 秒；收到任何信号/console 事件立即记录并退出）
"""
import ctypes
import os
import signal
import sys
import time

LOG = r"G:\workagent1\stock-tool\logs\signal_trap.log"


def note(msg: str) -> None:
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [trap pid={os.getpid()}] {msg}\n")


def on_signal(sig, frame):  # noqa: ARG001
    note(f"GOT SIGNAL sig={sig} ({signal.Signals(sig).name})")
    sys.exit(0)


def on_console(ctrl_type: int) -> bool:
    names = {0: "CTRL_C_EVENT", 1: "CTRL_BREAK_EVENT", 2: "CTRL_CLOSE_EVENT",
             5: "CTRL_LOGOFF_EVENT", 6: "CTRL_SHUTDOWN_EVENT"}
    note(f"GOT CONSOLE EVENT {ctrl_type} ({names.get(ctrl_type, 'unknown')})")
    return False  # False = 不拦截，继续传播


def main() -> None:
    note("trap started")
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGBREAK):
        try:
            signal.signal(sig, on_signal)
        except (OSError, ValueError):
            pass
    try:
        ctypes.windll.kernel32.SetConsoleCtrlHandler(on_console, True)
        note("console handler registered")
    except Exception as exc:  # noqa: BLE001
        note(f"console handler register failed: {exc}")
    while True:
        note("heartbeat")
        time.sleep(2)


if __name__ == "__main__":
    main()
