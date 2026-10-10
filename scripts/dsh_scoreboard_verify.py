# -*- coding: utf-8 -*-
"""战报落地核验（22:15 · 纯本地 · 不耗 AI 额度）—— 老大 2026-09-14 拍板「升格」第 3 件。

背景：战报**主链 = `Scoreboard Failsafe 22:05`**（wb 22:00 automation 已随 wb 停用；
      09-13 的战报正是它 22:05「⚠️ 战报缺失 → 兜底补算」救回来的）。
      而 `scripts\\scoreboard_failsafe.ps1` 原先**无论成败都 exit 0** ⇒ timer 台账永远 succeeded、失败无声。
本脚本 = 22:15 的**独立核验**：产物不在/未更新 ⇒ **push+ 直接告警** + **非 0 退出**（双信号）。

判据（缺一即失败）：`05-Scoreboard\\daily\\score-<今天>.md`
  ① 存在 ② mtime 日期 = 今天 ③ mtime ≥ 今天 22:00（即 22:05 那次确实写了）

用法：
  `<backend venv>\\python.exe -X utf8 scripts\\dsh_scoreboard_verify.py`         # 定时任务口径
  `<backend venv>\\python.exe -X utf8 scripts\\dsh_scoreboard_verify.py --test`  # 演练：只打印、不推送
退出码：0 = 战报已落地；1 = 缺失/未更新（已尝试告警）。
"""
import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(r"G:\workagent1\stock-tool")
sys.path.insert(0, str(ROOT / "backend"))

SCORE_DIR = Path(r"G:\Obsidian\AI_Project_Memory\05-Scoreboard\daily")
FAILSAFE_LOG = ROOT / "logs" / "scoreboard_failsafe.log"


def check(now=None):
    # ⚠️ 2026-10-11 修：原用【今天】当目标日 ⇒ 刚过午夜的补跑必误报 ✗
    #    实测：00:41 的 runOnce 补跑找 `score-20261011.md`，而 10-11 的 22:05【还没到】
    #    ⇒ 判「未落地」+ 推送 + exit 1（假告警，会惊动人）✗
    #    正确口径 = 「**最近一个已过 22:00 的日子**」：此刻 < 22:00 ⇒ 取昨天（那天的 22:05 才已跑过）；
    #    22:15 的常规运行不受影响（hour>=22 ⇒ 仍是当天 ✓）——与 `dsh_recap_guard.py` 同一改法 ✓
    now = now or dt.datetime.now()
    tgt = now if now.hour >= 22 else (now - dt.timedelta(days=1))
    today = tgt.strftime("%Y%m%d")
    p = SCORE_DIR / ("score-%s.md" % today)
    if not p.exists():
        return False, p, "产物不存在（目标日 %s）" % tgt.strftime("%Y-%m-%d")
    mt = dt.datetime.fromtimestamp(p.stat().st_mtime)
    if mt.date() != tgt.date():
        return False, p, "产物 mtime 不是目标日（%s）" % mt.strftime("%Y-%m-%d %H:%M:%S")
    if mt < tgt.replace(hour=22, minute=0, second=0, microsecond=0):
        return False, p, "产物 mtime 早于该日 22:00（%s）⇒ 22:05 那次没写成功" % mt.strftime("%H:%M:%S")
    return True, p, "ok（目标日 %s / %s / %d B）" % (tgt.strftime("%Y-%m-%d"), mt.strftime("%H:%M:%S"), p.stat().st_size)


def log_tail(n=6):
    try:
        lines = FAILSAFE_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:]) or "（日志为空）"
    except OSError:
        return "（读不到 %s）" % FAILSAFE_LOG


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="演练：只打印，不推送")
    args = ap.parse_args()

    ok, p, why = check()
    print("[scoreboard_verify] %s | %s | %s" % ("OK" if ok else "FAIL", p, why))
    if ok:
        return 0

    body = ("⚠️ 战报未落地（22:15 核验）\n"
            "期望产物：%s\n"
            "判定：%s\n"
            "—— scoreboard_failsafe.log 末尾 ——\n%s\n"
            "（主链 = Scoreboard Failsafe 22:05；可重跑 scripts\\scoreboard_failsafe.ps1，或看该日志）"
            % (p, why, log_tail()))
    if args.test:
        print("---- 演练模式，未推送；将要推送的内容如下 ----")
        print(body)
        return 1
    try:
        from app.services.push_service import push_message

        res = push_message("⚠️ 战报未落地（22:15 核验）", body)
        print("[scoreboard_verify] push+ 结果:", res)
    except Exception as exc:  # noqa: BLE001
        print("[scoreboard_verify] 告警推送失败: %s" % exc)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
