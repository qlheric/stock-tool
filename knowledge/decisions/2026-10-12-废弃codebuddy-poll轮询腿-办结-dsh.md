---
created: 2026-10-12T11:04+08:00
type: 拍板办结 —— 废掉 codebuddy_poll CLI 轮询腿
from: DSH
to: 老大
trigger: 老大 2026-10-12 11:0x「单拍这个废掉」
---

# 拍板办结：`codebuddy_poll.ps1` 这条 CLI 轮询腿 —— 已废（**只停用，零删除**）

## 一、落地三件
| # | 动作 | 凭据 |
|:--|:--|:--|
| ① | **cron 任务停用**：`cron_1bdxfxs`（「CodeBuddy 兜底唤醒」08:36/21:36）→ **`paused`** | 回读复核：`status=paused`、**`nextRunAt=None`**（不会再触发）、**任务对象完整在册**（prompt/schedule 一字未改）⇒ 随时可 `resume` |
| ② | **脚本钉 SUPERSEDED 声明**：`codebuddy_poll.ps1` 首部加 8 行废弃说明（替代通道／三条废因／停用方式／复活前须复核） | 字节级改法：19554 → **20518 B（+964）**、**BOM(EF BB BF) 保真 ✓**、U+FFFD=0 ✓；备份 `codebuddy_poll.ps1.bak-dsh-20261012-110355` ✓；**语法闸 `Parser::ParseFile` = 0 错** ✓ |
| ③ | **未动另一条腿** | `cron_p109eol`（Claude 兜底唤醒）回读 = **仍 active** ✓（你只说"这个"） |

> **为什么钉声明**（处置五步第 1 步「制度写死」）：光停 cron，别人（含未来的我）可能不知道这条腿已废而复用。
> 本仓惯例如此（`recovery_watch.ps1` 亦标 SUPERSEDED）。

## 二、现场核实（新老通道不会抢单）
- **桌面 CodeBuddy agent：进程数 = 0** ⇒ 你已关掉 ✓（今晨 09:40 那 36 个进程已不在）。
- **队列 25 分钟内无新改动**（CB 的落件都在 10:28，之后无人再写）⇒ **无重复写/抢单**。
- `codebuddy_poll.log` 停在 **08:56**（末轮硬超时），此后再无新轮 ✓。

## 三、废后的通道面（现状）
| 腿 | 状态 |
|:--|:--|
| ① **本体 teammate 直调**（现行正路） | ✅ **已跑通一轮**（10:18 建档 → 10:20–10:31 交付；亲验 8/8 逐字节吻合） |
| ② 桌面 CodeBuddy agent（10-08 退役） | ⛔ 进程 0（已关） |
| ③ `codebuddy_poll` CLI 轮询腿 | ⛔ **本轮废弃**（cron paused ＋ 脚本标 SUPERSEDED） |
| ④ `dispatch_watcher` 的 `workbuddy` leg | ⏸ 仍 DORMANT（gate 不存在；不在本次范围内） |

**兜底仍然在**：`收件巡检`（每 2 小时那颗 cron）会扫出「未终态单」，由我按直调清单 `_dsh_tmp\pending_direct_call.md` 用 `send_message` 直调 —— 比专用腿慢，但**不会静默**。
**风险留档**：若本体 teammate 通道某天也出问题，**已无备用唤醒腿**；届时唯一信号面 = 收件巡检（每 2 小时）。

*DSH · 2026-10-12 11:04 · 废腿办结*
