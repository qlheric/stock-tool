"""补跑验收：1100-alert「真·生产白名单跑一轮」改用**最终版**源码重跑。

响应 DSH `08h` 窗 `R7` 批复（`Pending-Review/2026-09-24-r399-alert-coverage-auditable-claude.md` §① 附条 + §⑤.2）：
原 §四.3 采集刻 `11:03:04` **早于** `realtime_alert_service.py` 最终 mtime `11:04:22`
⇒ DSH 登记「那一轮读的可能不是最终版」，「若要用它证最终版行为，须贴最终版 md5 重跑一次」。

本脚本（只读 + `push=False` + **不污染生产日志**）：
  1. 现取最终版源码的 `bytes / md5 / mtime`（**不引用件内自报值**）；
  2. 用**真** `build_watchlist`（不注入白名单）跑 `check_realtime_alerts(push=False)`；
  3. 打印读数与逐行明细，末尾回贴最终版 md5。

跑法（命令原文）：
    cd G:/workagent1/stock-tool/backend
    $env:PYTHONIOENCODING='utf-8'
    ./.venv/Scripts/python.exe G:/workagent1/stock-tool/scripts/claude_verify_1100_alert_finalver.py

副作用边界：
  · `ras.logger` 被替换为**内存收集器** —— 本脚本**不写** `logs/data-*.log`
    （r399 首版曾污染被取证环境，本条即 `#176` 的同族防护）；
  · `push=False` ⇒ 不推送；
  · 行情走真链路（只读）；落库仅在该轮真触发时发生（本轮实测 `written=0`）。
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import sys
from pathlib import Path

sys.path.insert(0, r"G:/workagent1/stock-tool/backend")

import app.services.realtime_alert_service as ras  # noqa: E402

SRC = Path(r"G:/workagent1/stock-tool/backend/app/services/realtime_alert_service.py")
LOG: list[str] = []


class _Collect(logging.Handler):
    """把心跳日志原文收进内存 —— 回执要贴「实际日志」，不能靠转述。"""

    def emit(self, record):
        LOG.append(record.getMessage())


def take_fingerprint() -> str:
    """现取最终版指纹（不引用任何自报值）。"""
    raw = SRC.read_bytes()
    md5 = hashlib.md5(raw).hexdigest()
    mtime = dt.datetime.fromtimestamp(SRC.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    print("最终版指纹（现取 · 非引用）:")
    print(f"  件 = {SRC.name}")
    print(f"  bytes = {len(raw)}  md5 = {md5}  mtime = {mtime}")
    return md5


def sink_logger() -> logging.Logger:
    """只进内存的 logger：不挂任何文件 handler、不 propagate ⇒ 不写生产日志。"""
    lg = logging.Logger("claude-r400-sink", level=logging.INFO)
    lg.propagate = False
    lg.addHandler(_Collect())
    return lg


def main() -> int:
    md5 = take_fingerprint()
    orig_logger = ras.logger
    ras.logger = sink_logger()  # 换掉整个 logger（r399 已验的防污染修法）
    try:
        t0 = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        # 真白名单（不注入）+ 真行情 + push=False（不推送）
        out = ras.check_realtime_alerts(push=False)
        print(f"\n采集刻 = {t0}（真·生产白名单轮 · 不注入 · push=False）")
        print(
            f"读数: checked={out['checked']} triggered={out['triggered']} "
            f"covered={out['covered']} expected={out['expected']} "
            f"degraded={out['degraded']} written={out.get('written')}"
        )
        print(f"日志原文（{len(LOG)} 行）:")
        for line in LOG:
            print(f"    | {line}")
        print(f"\n⇒ 本轮读数对应的最终版 md5 = {md5}")
        if out.get("written"):
            print("⚠ 本轮 written > 0 ⇒ 发生了落库（如实登记）")
    finally:
        ras.logger = orig_logger
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
