# -*- coding: utf-8 -*-
"""离线亲验 `job_morning_health`（09:45 自检）—— 捕获推送，不发真消息。

判断：今日锁定文件确实缺失 ⇒ 必须 ERROR + 推送；再临时造一个 ⇒ 必须静默。
"""
import logging
import os
import sys
import tempfile

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BACKEND)

captured = []


class RecLogger:
    """替换 jobs 模块的 logger —— 不依赖 handler 传递（首版就是栽在这里：
    该 logger propagate=False，我挂在 stocktool 上的 handler 根本没收到 ERROR）。"""

    def __init__(self):
        self.records = []

    def _add(self, lv, msg, *a):
        try:
            self.records.append((lv, msg % a if a else msg))
        except Exception:  # noqa: BLE001
            self.records.append((lv, str(msg)))

    def error(self, msg, *a): self._add("ERROR", msg, *a)
    def warning(self, msg, *a): self._add("WARNING", msg, *a)
    def info(self, msg, *a): self._add("INFO", msg, *a)
    def debug(self, msg, *a): self._add("DEBUG", msg, *a)
    def exception(self, msg, *a): self._add("ERROR", msg, *a)


import app.services.push_service as ps  # noqa: E402
import app.collectors.jobs as jobs  # noqa: E402

ps.push_message = lambda title, content: captured.append((title, content)) or {"fake": True}
rec = RecLogger()
jobs.logger = rec  # 直接换模块 logger（同模块内 `logger.error` 会取到这个）

print("== 阳性：今日锁定文件缺失 ⇒ 必须 ERROR + 推送 ==")
rec.records.clear()
captured.clear()
try:
    jobs.job_morning_health()
except Exception as e:  # noqa: BLE001
    print("  调用异常:", type(e).__name__, str(e)[:120])
errs = [m for lv, m in rec.records if lv == "ERROR"]
infos = [m for lv, m in rec.records if lv == "INFO"]
print("  ERROR 行 =", len(errs))
for m in errs[:2]:
    print("     ", m[:150])
print("  推送 =", len(captured))
for t, c in captured[:1]:
    print("     ", t, "|", c.replace("\n", " / ")[:130])
print("  INFO 行 =", len(infos))

print("\n== 阴性：临时造今日锁定文件 ⇒ 必须静默（无 ERROR、无推送）==")
from app.services.morning_service import _morning_cache_path  # noqa: E402
import datetime as dt  # noqa: E402

p = _morning_cache_path(dt.date.today().isoformat())
made = False
if not p.exists():
    p.write_text('{"results":[],"scanned":0,"_dsh_negative_control":true}', encoding="utf-8")
    made = True
rec.records.clear()
captured.clear()
try:
    jobs.job_morning_health()
except Exception as e:  # noqa: BLE001
    print("  调用异常:", type(e).__name__, str(e)[:120])
errs2 = [m for lv, m in rec.records if lv == "ERROR"]
print("  ERROR 行 =", len(errs2), " 推送 =", len(captured), " INFO 行 =", len([1 for lv, m in rec.records if lv == "INFO"]))
print("  ⇒", "✅ 阴性通过" if not errs2 and not captured else "❌ 阴性误报")

if made:
    p.unlink()
    print("  （已删除阴性对照用假文件；复核存在性 =", p.exists(), "）")

print("\n== 结论 ==")
ok = (ERR_POS > 0) and (PUSH_POS > 0) and (not errs2) and (len(captured) == 0)
print("  阳性响 + 阴性静默 ⇒", "✅ 自检判据成立" if ok else "❌ 判据不成立")

