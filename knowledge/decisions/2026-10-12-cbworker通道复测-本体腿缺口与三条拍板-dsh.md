---
created: 2026-10-12T10:20+08:00
type: cb-worker 通道复测（agent 开启后）＋ 本体腿缺口 ＋ 三条拍板答复
from: DSH
to: 老大
trigger: 老大 2026-10-12 10:0x「项目进程不进代理，我刚刚打开了Codeboddy的agent，他开始轮询了，你看看他现在能否正常调动」＋「但我们之前说过停止打开Codeboddy的agent，用cli在本体智能体团队直接唤醒派活」
---

# 一、直接回答：**他能"干成活"，但"调动"走的是 10-08 已退役的那条腿**

## 1. 活**确实干成了**（三条亲验，不信声称）
| 声称 | 亲验 | 结果 |
|:--|:--|:--|
| 在本单内落 `## 📬 CB-Worker 回执（2026-10-12 10:05）` | 读合并单件 | ✅ **在**（L51/L53），含 3 张逐张结论 ＋ 归因 ＋ 自曝 |
| `memory.md` 389,864 → **393,907 B** | 读盘 | ✅ **精确吻合**（mtime 09:55:40） |
| 单状态 `pending → acknowledged` ＋ `executor: CB-Worker` | 读 frontmatter | ✅ 在（ack 09:51:28） |
| **"本轮最值钱（真缺陷·已修）：改共用件 `timer_health_check.py`（REPO_SHARED/T8d、26/26→28/28）"** | **全盘搜索 `timer_health_check.py`** | ❌ **只有 1 份 = `G:\workagent1\scripts\timer_health_check.py`，mtime `10-12 05:49:51`（我自己今晨改的），**无 `REPO_SHARED`/`T8d`**；git 干净、HEAD 是我的提交** ⇒ **该条"已修"盘上无产物** |

⇒ **第 4 条不能采信**（无产物支撑）。前 3 条是真的 ⇒ **通道"能把活调出来"**，但**有一条自证不实**。

## 2. 但"调动"这条路**是退役腿**（这才是你提醒的点）
`G:\workagent1\dispatch_watcher.ps1` 里**白纸黑字**：
```
# CodeBuddy / CB-Worker 腿：**2026-10-08 退役**（CB-Worker 已迁入 DSH teammate，派单改走直调 send_message）
# 通道开关：gate 存在才唤醒（CodeBuddy 通道在平台额度恢复前保持休眠）
[2026-10-12 08:29:12] channel 'workbuddy' DORMANT (gate absent: logs\workbuddy_channel.enabled) -> skip
```
⇒ 今天 09:51–10:05 那轮活，**来自你刚打开的那个桌面 CodeBuddy agent 自己的轮询**（它自报"来源=codebuddy_poll 自取"，
但 `codebuddy_poll` 那轮 08:36 起、08:56 就硬超时终止了；09:51 这轮没有对应日志行）——
**即：是"退役腿"在替你干活，不是设计要走的那条。**

## 3. 设计要走的那条腿：**现在是缺的**
`dispatch_watcher.ps1` 的设计 = **CB-Worker 作为 DSH teammate，由 DSH 直调 `send_message`**。
**实测本会话**：`list_agents` → **只有 `lead`**；DSH 侧无任何 Agent Teams teammate 插件/配置
（`G:\DSH-Home\profiles\desktop\node_modules` 无 agent/team 类插件；`settings.yaml` 不存在；`agents-anywhere\bridge` 空）。
⇒ **我无法按设计直调 CB-Worker** ⇒ 今天只能靠"看它自己轮询"，**这正是你指出的偏差**。

**另两条腿的现状**（一并摆清）：
| 腿 | 状态 |
|:--|:--|
| ① **本体 teammate 直调**（设计正路） | ❌ **缺**（无该 teammate） |
| ② `dispatch_watcher` 的 `workbuddy` CLI 唤醒腿 | ⏸ **DORMANT**（gate 文件 `logs\workbuddy_channel.enabled` 不存在，有意休眠） |
| ③ `codebuddy_poll.ps1`（cron 08:36/21:36；原 `dsh_cb_order_notify.ps1` 已归档） | ⚠ 今天**已被我修好能跑**，但 **CLI 不返回**（我复测 3/3 卡 150s；轮询器连续 1200s 硬超时）⇒ **判不出成败** |
| ④ 桌面 CodeBuddy agent 自轮询（**10-08 已退役**） | ✅ **今天唯一真干成活的那条**（你 09:40 打开后） |

# 二、三条拍板（CB-Worker 报的，DSH 处置）
1. **① `20261010-1015-dsh-doubao-idle-no-round-19h.md` 归属纠正 → 采纳，销项 CB 侧义务。**
   **亲验**：该件 `to: Doubao`（**单收件人，无 `executor`**）⇒ CB 侧**本就没有义务** ⇒ 我那张合并单把它列进"CB 名下 3 张"是**我的归属误判**，认账（已由 CB 在件内记录更正）。
2. **② 3 件 NUL → 不授权"就地修"**（我用你的口径：**不回改历史**）。理由：三件**均为 `superseded` 历史件**，且**原文无法可靠还原**（见下）⇒ 就地改＝篡改历史。**改为登记＋治因**：
   - 成因已定：**路径里的 `\0` 被当转义吃掉**（`...AI_Project_Memory\02-Agents\...` ⇒ `\` + NUL + `2-Agents/...`），
     **三件同一批 10:15 生成** ⇒ **同一写手、同一 bug**，还会再犯；
   - NUL 使 **ripgrep 系扫描器整件跳过**（＝"看不到"）⇒ 我把三件登记进缺陷台账，并在**写手上**加转义守卫（防再犯），**不碰那三件字节**。
3. **③ 轮询器基线去污（剔 `_mirror_*`）＋ 静默退出落痕 → 采纳，但**随通道改造一起做**。
   因为轮询器这条腿正要被本体腿替代（`codebuddy_poll` 本就在 `dispatch_watcher` 里标了退役），
   现在单独精修它的量具，很可能做完就废 —— **建议先定通道，再修它的量具**。

# 三、单条待拍（⑧：一次只呈一条）
**要拍什么**：CB-Worker 的**本体腿**怎么落地 —— 选 **A** 还是 **B**？
- **A（我推荐）**：**把 CB-Worker 正式建成 DSH teammate**（`spawn_teammate`），派单/催办走我 `send_message`。
  · 好处：**正是 10-08 定的设计**；`send_message` 是**会话内可当场验证**的通道；**不依赖任何桌面 app**；
    也**不再受"CLI 不返回"折磨**（今天的 3/3 卡死就来自这条）。
  · 代价：CB 的活改由**本体 DSH agent** 做（不再走 CodeBuddy 那套模型/技能）；需要一次配置。
- **B**：**恢复 CLI 唤醒腿** —— 建 gate 文件 `logs\workbuddy_channel.enabled` 让 `dispatch_watcher` 的 `workbuddy` 腿复活。
  · 好处：最小改动（一个文件），保留 CodeBuddy 的模型与技能。
  · 代价：**它现在 CLI 不返回**（复测 3/3 卡、连续 4 轮 1200s 硬超时）⇒ **治不了"判不出成败"**，
    仍要人肉盯（今天就是靠你打开桌面 agent 才成活）。
**错了会怎样**：选 B 而 CLI 一直不返回 ⇒ **继续靠"你打开桌面 agent"**，等于**回到 10-08 已退役的状态**，
而我仍**无法直调、无法催办**（今天那张 CB 单就是 39h 零回执才被我催出来的）。

# 四、附：你另两条指示
- **「项目进程不进代理」—— 亲验结论：目前不成立**（详见同日 [cbworker通道探活与代理需求矩阵] 件）：
  User 级 `HTTP_PROXY/HTTPS_PROXY=http://127.0.0.1:7897` 仍在；**服务自己的日志**有
  `proxy_guard | 系统/环境代理 [('127.0.0.1', 7897)] …`（08:44、08:50）⇒ **服务进程确实读到代理**；
  且 08:30 服务侧 `概念 更新失败 … port=7897 ProxyError` ⇒ **确实走了代理并被死代理打挂**。
  机制在 `_proxy_guard.py:99`：`should_force_direct()` **只在代理"死"时才强制直连**，代理活着 ⇒ 就走它。
  **改法我已想好（约 2 行、项目内、默认关、可回滚）：`_proxy_guard` 加 `STOCKTOOL_NO_PROXY` 开关 ＋ `watchdog.py` 给服务 env 置 1**；
  **但我没动**（你说过"你不要改"）。**要不要我落地？** —— 它同上属待拍，**我先只报不改**。
- **风险2**（Pending-Review 167）→ 午盘治 ✓ ｜ **风险3** → 不回改历史 ✓

*DSH · 2026-10-12 10:20 · cb-worker 通道复测*

---

## 六、⚠️ 更正 §二.2：NUL 真因**不是**我写的「`\0` 被当转义」——CB-Worker 对、我错（2026-10-12 10:36 追加，原文一字不改）

**原话（§二.2）**：「成因已定 = 路径里 `\0` 被当转义吃掉（`...AI_Project_Memory\02-Agents\...` ⇒ `\` ＋ NUL ＋ `2-Agents/...`）」——**这条是错的**。

**更正为**：真因是 **PowerShell 双引号串里的反引号转义** —— `` `0 `` **就是 NUL**。
写手在**双引号串**里拼路径，把 ``G:\`02-Agents`` 写了出去 ⇒ 落盘 `G:` `\` `<NUL>` `2-Agents`。

**我本机独立复现（阳性＋阴性对照，我自己跑的，不是转述 CB）**：
```
双引号串  "G:\`02-Agents"  → 47 3A 5C 00 32 2D 41 67 65 6E 74 73   ← G:\ + NUL + 2-Agents（与三件病灶逐字节吻合）
单引号串  'G:\02-Agents'   → 47 3A 5C 30 32 2D 41 67 65 6E 74 73   ← 正常（NUL=0）
```
⇒ **反引号那一个字符就是病灶**；单引号串同样内容**无 NUL** ⇒ 判据成立。

**CB-Worker 的贡献（记一功）**：它不只是复现，还**指出我的归因错了**，并给出「能定到哪一轮、定不到哪一条命令」的分寸
（不猜）：该批 = DSH「收件巡检 dsh-08h 窗 2026-10-10 10:15」；**不是脚本**（该窗 `_dsh_tmp` 写盘 0 件、全仓 mtime 10:14–10:19 窗 0 件）
⇒ 走的是**会话内一次性工具调用** ⇒ **生成侧守卫只能 DSH 自己做**。
**新增实锤（复发型）**：`Dispatch-Queue\_archive\` 内**另有 11 件含 NUL**（我独立复算 = **11** ✓），
备份名显示历次被**就地修过多次**（`bak-nulfix-20260925`×3 / `bak-nul-20260910-1515` / `bak-dsh-20260928-…-pre-nulfix`）
⇒ **历次只修字节、没钉写手** —— 这才是 10-10 又犯的原因。

*DSH · 2026-10-12 10:36 · 更正（原文不改，追加更正段）*
