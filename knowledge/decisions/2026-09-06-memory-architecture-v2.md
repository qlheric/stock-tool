---
date: 2026-09-06
tags: [架构, 决策, 记忆架构]
summary: Obsidian 长期记忆架构 v2 优化方案——现状分层图、业界对照、审计问题、分级优化、待拍板项（老大 9-06 上午拍板）。
confidence: ✅ 基于 9-06 全库审计 + 文献调研 + mnemon 运行实践
---

# Obsidian 长期记忆架构优化方案 v2（2026-09-06）

## 一、现状记忆分层（我们现在的样子）

```mermaid
flowchart TB
    subgraph 高频[mnemon Runtime 每轮注入]
        U[USER.md 9条 老板画像]
        M[MEMORY.md 18条 高频规则]
    end
    subgraph 检索[mnemon Documents 11份 可检索]
        D1[能力卡片/决策记录]
    end
    subgraph 长期[mnemon Memory Spaces 本地SQLite]
        S[跨会话事实]
    end
    subgraph Vault[Obsidian 镜像·人手可编辑权威源]
        I[00-Inbox 112件<br/>收件箱+队列]
        P[01-Projects 93<br/>decisions/troubleshooting/briefs]
        A[02-Agents 26<br/>员工config/memory]
        K[03-Knowledge 49<br/>References/How-To/Concepts]
        SS[04-Sessions 29 会话快照]
        SB[05-Scoreboard 22 战报]
        T2[05-Templates 空]
        AR[06-Archive 空]
    end
    高频 <--> Vault
    检索 <--> Vault
```

三层分工（老大 9-05 拍板）：高频必读→MEMORY.md 每轮可见；完整叙事→Documents 可检索；跨会话事实→Spaces 长期存储；vault 互为镜像、人手可编辑、权威源。

## 二、业界对照

| 业界 | 我们 | 结论 |
|---|---|---|
| MemGPT/Letta 分层（core 常驻+archival 外置+自我管理 block） | mnemon 三层同构 | ✅ 方向对；缺员工自我管理 memory blocks→自进化三件套补 |
| Generative Agents 记忆流→反思→计划 | 递件=observation、21:00 复盘=reflection | 🔧 反思必须落计划+下轮回验（已在协作方案 P2 立） |
| 容量满递归摘要驱逐 | MEMORY.md 10KB cap 自动压缩 | ✅ 已有 |
| PARA（按可执行性组织+归档） | 01-06 顶层行动导向，但 Archive/模板空转 | 🔧 归档流水线（见下） |
| frontmatter 克制原则 | from/to/date/type 四字段 | ✅ 保持最小集，勿扩 |
| 团队知识库必然退化（Matuschak） | 03-Knowledge 已开始流水账化 | 🔧 原子化+轮值重构职责 |
| provenance（决策带数据日期+依据） | confidence 字段试点 | 🔧 推广到决策/数据类笔记 |

## 三、审计问题（记忆侧）

**P0**
1. 五账本面不同步（Tasks/schedule/queue/config/handoff 五个写入面未收敛）——见协作方案 P0-1，记忆侧根因=**没有"唯一权威写入面"约定**。
2. DSH 双记忆源失同步（deepseek/memory.md 过期 4 天 vs mnemon MEMORY.md）——**DSH 自己没有"记忆同步 SOP"**。

**P1**
3. 00-Inbox 膨胀 112 件：AI-Suggestions 36 + Drafts 20 + Pending-Review 42——审毕件不归档（06-Archive 空），收件箱沦为档案室，检索成本上升。
4. Pending-Review frontmatter 执行率仅 40%（其余目录 80-100%）。
5. 05-Templates 空——模板机制未运转（递件模板/反馈模板/派单模板都该在这里出）。
6. README.md 过时（8-30 版）、AGENTS.md 头部职责表未含 dispatch/scoreboard 新目录。

**P2**
7. 命名日期语义混乱（Pending-Review 用截止日、其他用创建日 → "未来文件"）。
8. 知识库混运行产物（.txt 测试结果×18、.pyc）。
9. scoreboard 变体文件同目录。
10. 员工记忆三处分散（本地平台/本地文件/Obsidian）无同步主从约定（wb 平台记忆曾停在 9-01）。

## 四、优化措施（分级）

### P0 立即（9-06 上午）
| # | 动作 |
|---|---|
| M0-1 | **唯一权威写入面约定**：任务状态=Tasks.md（DSH 唯一写）；排期=schedule.md（DSH 唯一写）；派单=DQueue（状态机）；递件=AI-Suggestions；员工自身状态=各自 config。写入面职责表入 AGENTS.md。 |
| M0-2 | **DSH 记忆同步 SOP**：每次 mnemon MEMORY 变更 → 同日同步 02-Agents/deepseek/memory.md 摘要（反之亦然）；周复盘互核。本次先补同步过期 4 天的内容。 |
| M0-3 | 台账对账（Tasks/schedule/handoff 补 9-05/9-06 事件）——与协作方案 P0-1 同一动作。 |

### P1 本周
| # | 动作 |
|---|---|
| M1-1 | **归档流水线**：审毕件（📬 已批）由收件员每班归档→06-Archive/<月>/，同班更新 INDEX；Pending-Review 42 件历史件批量处置（已验收→归档，待验收→留） |
| M1-2 | **模板落地**：05-Templates 建 3 模板（递件/派单/回执），收件员+员工递件时套用；README 模板说明更新 |
| M1-3 | README.md 重写 + AGENTS.md 职责表/链路统一 |
| M1-4 | 员工记忆主从约定：Obsidian 为索引+高频入口、平台本地为运行态、每周日同步（自进化三件套补充条款） |

### P2 制度
- 命名规范：文件名一律创建日（截止日进 frontmatter due）；
- "知识库只放 md"约束，运行产物（.txt/.pyc）清出或入 data/ 目录；
- scoreboard 变体进 tuning/ 子目录；
- 03-Knowledge 原子化：按"概念/经验"一条一笔记，DSH 周日轮值重构；
- 决策/数据笔记带 provenance（数据日期+依据+confidence）。

## 五、待老大拍板项（2026-09-06 10:2x 已全部拍板）

1. **归档流水线档位** → ✅ 老大拍板 **先保守档一周**（DSH 每天手动归档；第 1 批 14 件已入 06-Archive/2026-08，INDEX 已建；稳定一周后转自动）。
2. **历史 42 件** → ✅ 老大拍板 **分 3 天渐进清**（剩 28 件，第 2 批 9-07、第 3 批 9-08）。
3. **员工记忆主从约定** → ✅ 老大拍板 **立为硬条款**（Obsidian 权威主档/平台运行态副档/周日对账；DSH 论证对新项目无副作用——Team OS 标准件，已入 AGENTS.md+三员工 config+multi-ai-team-os skill）。
