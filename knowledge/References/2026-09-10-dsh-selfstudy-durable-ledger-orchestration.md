---
date: 2026-09-10
tags: [自学, DSH, 多智能体, durable-ledger, 编排, TeamOS产品, 设计启示]
summary: DSH 自主自学（动脑轮询第④句）——精读 agent-bus / agent-teams / Anthropic 多智能体三份一手材料，提炼 7 条编排定律与对 Team OS 产品的设计启示
related: [2026-09-09-ai-team-management-research, 2026-09-09-ai-team-competitor-scan, 2026-09-10-team-os-product-handoff]
---

# DSH 自学笔记：多智能体团队的「账本与编排」（一手材料精读）

> 触发：团队 OS 动脑轮询第 ④ 句（空闲自学）——昨日只做改进未做学习，老大点出后补课。
> 材料（均本地抓取核读，非二手转述）：
> - `dsh-agent-bus` README（MistyBridge，MIT）——durable ledger / review loop / DAG
> - `dsh-agent-teams` README（NanmiCoder，MIT，★~1.5k）——captain/durable members/DAG/质量门
> - Anthropic《How we built our multi-agent research system》（2025-06-13，官网原文）

## 一、核心提炼：7 条编排定律

1. **任务是"工作项"，不是消息**。任务 = body + 验收标准 + 指定 reviewer；消息只是 ping。**"把工作当聊天 = 卡住；把聊天当工作 = 丢验收"**（agent-bus）。
2. **状态机 + 同 id 返工**。任务状态显式流转（queued→submitted→working→completed→settled）；reviewer 打回时**id 不变**（agent-bus）。改派要**吊销旧 attempt + 等旧 worker 静默**（agent-teams 的 attempt_id / quiesce），防"两个大脑同时写"。
3. **DAG 派发 + 失败传播**：下游只在**上游 settled 后**才派；终态失败沿链传播，不留孤儿 worker（agent-bus）。好处=不再靠"父 agent 记得派下一步"。
4. **崩溃可恢复是生产化的分水岭**：账本 + inbox checkpoint 活过重启，引擎**自动重新唤醒搁浅任务**（agent-bus）；Anthropic 同调——"errors compound，**要能从中断点 resume 而不是从头重跑**"，并配确定性护栏（重试/检查点）。**我们的 markdown 队列因无账本，今天已经被"脱节/乱码/状态误翻"咬过三次。**
5. **handoff 要带上下文**：上游 settle 时附"数字+决策+注意事项"随流下行，下游读链条而非考古（agent-bus）。Anthropic 更狠：**subagent 产物直写文件系统，绕开会话中转**，避免"传话游戏"失真——**这正是我们"落盘+回执"的洋版本**。
6. **委派必须写清四件套**：objective / 输出格式 / 工具与来源 / 边界。否则 agent 重复劳动或留缺口（Anthropic 实例：一支去查 2021 芯片危机，另两支重复查 2025 供应链）。
7. **端状态评估 + 小样本起步**：多智能体路径不唯一，评"终态对不对"而非"步骤像不像"；复杂流程按检查点分评；评估集**从 ~20 条真实案例起步**，不要等"数百条大评估"（Anthropic）。配 LLM-as-judge + rubric。

## 二、对我们 Team OS 产品的直接设计启示

| 我们的支柱 | 材料给的具体做法 | 我的落地建议 |
|---|---|---|
| **A durable ledger** | 状态机 + attempt_id/吊销 + resume sweep + handoff | SQLite 账本字段：`task_id/state/owner/attempt_id/dependencies/reviewer/acceptance/handoff/verdict`；markdown 降为**只读呈现层**（我们今天的乱码/脱节根因即"把人读文件当数据库"） |
| **B 制度模板包** | captain 先用 staged plan（roster+DAG）**待批**才 spawn（agent-teams 的 Approve & Run） | 项目实例化 = **先出一份"组织与流程草案"给老板批**，再落盘实例化——天然契合"你拍板"的运作方式 |
| **C 统帅视图** | 活动面板读磁盘真相 + DAG + per-member model 显示；每任务 token 成本可视 | 面板三件：进度分段 + 花名册 + 任务 DAG；**每员工/每任务 token 与耗时**（成本真相） |
| **D 员工成长** | 质量门（需求→实现→验证→评审→集成契约，自动返修/复评） | 员工履历 = 质量门通过率 + 返工率 + 首过率，比"分数"更硬 |
| **差异点（我们独有）** | 两者都假设"员工=同 runtime 的 session" | 我们管的是**异构商业 AI 员工**（平台身份/记忆/计费），且**人类老板在环**——ledger 的 owner 是"平台用户身份"，验收门有一道"老板拍板" |

**我们立刻能抄的三件（低成本）**：
1. 派单件 **frontmatter 加 `deps` / `acceptance` / `attempt`** 三字段（markdown 层先兼容，账本化后直连）；
2. **返工同一 id**（今天 b-row/2110 那种"另开一单"改为原单返工+版本号）；
3. **兜底扫描**：定时扫"ack 超时/产物缺失/孤儿 attempt"（我们已有雏形：收件员 + 战报 H3；把判据做成自动 resume 而非只报告）。

## 三、带进产品需求讨论的 3 个问题
1. 我们的账本 owner 字段要不要**直接绑平台身份**（Claude CLI 会话 id / WB automation owner_user_id / 豆包会话）——今天 WB 修 automation 就是"owner 未绑"的实例，说明**身份是一等公民**；
2. "老板拍板"作为一等状态（`awaiting_boss`）是否进状态机（vs 只在聊天里等）；
3. 质量门要不要**按角色族配置**（工程=测试+diff；设计=视觉复核；管家=台账对账）。

## 四、DSH 能力缺口清单（自建，用于后续自学选题）
- [ ] 分布式任务账本实现（SQLite WAL / 幂等 resume / 时钟与租约）——**P0，架构步要用**
- [ ] 质量门与评估集（eval-bank 设计：真实失败样本 → 回归集）
- [ ] 异构平台适配层（Claude CLI / WB automation / 豆包应用 的身份与唤醒差异）
- [ ] 成本与产能建模（token 分账 / ROI / 产能预算）
- [ ] 文档与制度版本化（模板包语义版本、迁移策略）

*DSH · 2026-09-10 · 自主自学产物（文献笔记带出处）*
