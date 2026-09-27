---
date: 2026-09-26
tags: [版本里程碑, beta4, 决策]
summary: 老大 2026-09-26 16:5x 拍「立」：stock-tool 进入 Beta 4（0.2.0-beta4）——员工体系迁入 DSH 智能体团队。进入条件、含义与动作清单。
---

# Beta 4 里程碑决策（2026-09-26 老大定）

## 版本轨迹
- Beta 1 → Beta 2（`0.2.0-beta2`）：两级架构 + 进化理想启动 + 协作体系成形
- Beta 3（`0.2.0-beta3`，9-05 收口）：记忆体系上线 + 员工自进化体系上线 + 全员交付收口
- **Beta 4（`0.2.0-beta4`，本件）**：**员工体系迁入 DSH 智能体团队** —— 员工从"外部 CLI 进程 + 定时轮询"变为"**DSH 内 teammate + 按需直调**"

## 进入条件（2026-09-26 当日实测，全绿）
1. ✅ **智能体团队上线**：desktop 主体 profile 装入 `@deepseek-ai/dsh-experimental-agent-team-profile` `0.1.5-alpha.2`（bundles 已含；`--dump-config` 核：三件套 `agent-team`/`tool-agent-team`/`ui-agent-team` 在，四个旧 `tool-subagent*` 条目 `disabled=true`，`session-persistence-jsonl` 在，**0 条「did not activate」**）。
2. ✅ **首个 teammate 落地并产出可核件**：`cb-worker` 承接共享任务板 `task-1`（claim→complete rev3），交付 `03-Knowledge/2026-09-26-CB-Worker迁入DSH智能体团队-dsh.md`（= `20,188 B` / `175` 行 / md5 `43D6FCFD95A998156DAAC6FD24ADDFD9`；**DSH 亲验逐值相符**）。
3. ✅ **员工唤醒架构改造**：弃 30 分钟轮询 → **按需直调 ＋ 每日两次兜底**（`Claude 兜底唤醒` `30 8,21 * * *`／`CodeBuddy 兜底唤醒` `35 8,21 * * *`）；`dispatch_watcher` 秒级唤醒**保持不变**。制度已入 `AGENTS.md`「🧭 制度增补」B 段。
4. ✅ **CB 通道退役（不可逆，故必须记）**：CodeBuddy **平台额度耗尽**（`2026-09-26 16:54` 实测 `429 额度已用尽`）；其 CLI 的 **agent 模式卡在启动闸**（产品配置）不返回（自配 DeepSeek key 注入亦绕不过，同端点同密钥纯 HTTP 仅 `0.2~1.3 s` 即 `200`）⇒ **平台额度不恢复则 CB 通道不可用**，职责由 **DSH 内 teammate `cb-worker`** 承接。
5. ✅ **编制决定（老大 2026-09-26 拍）**：**Claude 保真身**（继续走其 CLI 通道，**不上团队花名册**——因为 teammate 跑 DSH 自身模型，上花名册＝换脑子）；**豆包维持原样**（无 CLI，不进团队）。

## Beta 4 含义
- 团队形态从「**N 个外部 CLI 进程 + 定时轮询互等**」进入「**DSH 内 roster/共享任务板/持久消息**」。
- 直接收益：**空转轮次归零**（CB 历史 `146` 轮里 `57%` 列的全是已 `acknowledged` 旧单；Claude `4.4 h/日`＋CB `8.2 h/日` 会话时间为空转）；**CodeBuddy 桌面应用可长期关闭**（实测可用内存 `17.9 → 21.8 GB`）。
- 遗留缺口（由 teammate 自省提出，登记待办）：**宿主层轮次量具**（产物面基线/硬超时/防重叠锁在 teammate 会话无等价入口）／**vault 队列 ↔ 共享任务板映射**／**附件通道**。

## 版本动作
- `frontend/package.json` version `0.2.0-beta3` → `0.2.0-beta4`；
- `README.md` 当前项目行同步；`AGENTS.md`「📌 项目当前版本状态」块同步（权威决策件指本件）；
- 随**当日基线提交**入库（依据 `2026-09-25-baseline-commit-and-commit-discipline.md` §二：每交易日收盘后由 DSH 做一次基线提交）；
- **员工送达**：走「全员送达检查点」（`AGENTS.md` §B2），并升 `rule_version_for_pollers` `v1.8.79 → v1.8.80`。

## 已知缺陷（随本版登记，不阻塞）
1. 🟡 实验包 `typert-loader`：`agentTeams/createTask` 参数 codec 无 `create()` 工厂 ⇒ 启动有 `1 entry did not activate` 告警；**工具面实测正常**（`createTask` 真建成任务），**归上游**。
2. 🔴 **默认沙箱（`workspace-write`）下 teammate 的 `pwsh` 输出会被静默吞掉**（返回空、`exit 0`、零报错）⇒ 员工工程活**必须**跑在 `DSH_PERMISSION_MODE=danger-full-access`（实测同命令即原样返回）。
