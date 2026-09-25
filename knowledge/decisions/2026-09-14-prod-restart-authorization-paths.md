---
type: 决策（生产重启授权路径登记）
from: DSH
to: 全员
created: 2026-09-14
status: active
ref: 老大 2026-09-14 18:0x 拍板「写」；缘起 = 收件巡检 A2 项（在册 43 次）定性
---

# 生产重启授权路径登记（stock-tool 后端 8765）

> **为什么要有这一份**：2026-09-12 23:04:51 那次生产重启（为 `SCHEMA_SELFHEAL=on` 生效）被巡检读成「**授权来源在 vault 无落库**」，**在册 43 次**。
> 2026-09-14 亲取归档日志查清：**执行者 = `StockPulseWatchdog` 自愈通道**（日志逐字见 §三）—— 它不是人工计划重载，
> **按设计不需要 UAC/人工授权**，所以 vault 里本来就不会有它的"授权书"。
> ⇒ 病因 = **制度上没有承认「自愈通道」是一条授权路径**。本件即补上。

## 一、谁是合法的重启执行者（四条路径）

| # | 路径 | 触发方式 | 授权依据 | 需人工？ |
|---|---|---|---|---|
| 1 | **`StockPulseWatchdog` 自愈通道** | 计划任务每分钟跑 `scripts\watchdog.py`（SYSTEM）；判「端口 OK 但 `scheduler_alive.txt` 过期 ≥900s」⇒ kill + 拉起 | **设计内授权**（D7 方案B：`schedule.md` D7 行 / `knowledge/troubleshooting/2026-08-28-scheduler-stall.md`） | ❌ |
| 2 | **一次性重载脚本 `scripts\dsh_reload_stocktool.ps1`** | DSH 回拨 `scheduler_alive.txt` mtime ⇒ **复用路径 1** 完成重载 | DSH 执行权（等同调用路径 1）；**全程不得手工杀进程** | DSH 发起 |
| 3 | **UAC 单点重启 `scripts\restart_service_oneclick.ps1`** | 自提权 + **人工点「是」**（headless 不可执行） | **老大本人**当场授权（会话内点名） | ✅ 老大 |
| 4 | **收盘后统一重载窗口** | 老大令「等收盘统一重载」⇒ 当日 15:05 后走路径 2 | 老大令（已载 `AGENTS.md` / USER.md） | 老大定窗口，DSH 执行 |

## 二、规矩（三条）

1. **路径 1 不计为越界**（设计内），但**必须可追溯**：每次重启都要留下**独立证据** —— `[watchdog] ... suspect stall; restarting service...` 与
   `[watchdog] launching: ...` **两行成对**出现，且进程 pid 前后变化可核。
2. **不许绕开路径 1 / 2**：任何「手工 kill 生产后端」都不在授权路径内（**红线**）。
3. **重启后必须亲验**：`GET /api/v1/health` = 200 + 今日日志续写 + 调度器任务数（对照 `schedule.md` §二）。

## 三、实证留档（2026-09-14 亲取 · 归档日志逐字）

```
2026-09-12 23:04:45 [watchdog] scheduler alive marker stale (910s), suspect stall; restarting service...
2026-09-12 23:04:51 [watchdog] launching: python.exe -m uvicorn app.main:app --port 8765
```

- 源：`G:\workagent1\stock-tool\logs\archive\watchdog.log.20260914-0758`
- 互证：`logs\asus_watch_timeline.log` 同日 `WATCHDOG_STALL 23:04:45 → 重启后 pid 72856`（与派单里记的 `53816 → 72856` 一致）
- ⇒ **结论：该次重启 = 路径 1，非越权、非「无授权」。**

## 四、顺带发现（在册 · 归「marker stale 判据」项）

同夜 **11 分钟内重启 4 次**（`22:53:34 / 22:59:34 / 23:01:34 / 23:04:45`，每条后均带 `launching`）⇒ `watchdog.py` 的 **30 分钟冷却当晚未生效**；
而 2026-09-14 15:12 实测冷却**生效**（日志有 `in restart cooldown, skip`）⇒ 疑 `_mark_stall_restart()` 写 `logs\watchdog_stall_restart.txt` 时**静默失败**（该函数吞 `OSError`）。
**待查，属主会话范围。**

*DSH · 2026-09-14 · 依据老大 2026-09-14 18:0x 拍板「写」*
