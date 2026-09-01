---
date: 2026-09-01
tags: [技能盘点, 团队, 采用决策, 巡检]
summary: 老大指令的全员技能盘点——四员工技能/插件/素材库价值评估；采用 6 项（E2E 基建/平行审查流程/前端结构评分/astock 备源 diff/uzi 深度分析/技能巡检规则）；发现并修复 Claude dsh-stock-tool 技能过时危险信息。
---

# 全员技能盘点与采用决策（2026-09-01，老大指令）

## 盘点方法
DSH 派勘察专员只读深读四员工技能库（Claude 9 用户技能 + 39+15 插件市场、WorkBuddy `.workbuddy` 全家桶、豆包 MCP、DSH `~/.dsh/skills` + Vault 素材库），DSH 结合项目现状做采用决策。

## 四员工技能价值速览

| 员工 | 高价值 | 中/低 |
|---|---|---|
| Claude Code | webapp-testing（Playwright E2E，DSH 无此通道）、frontend-design/hallmark（前端反slop+audit）、dsh-stock-tool（协作手册）、skill-creator（方法论）；插件：code-review（4agent并行）、pr-review-toolkit（6专项）、security-guidance（三层安全）、playwright MCP、mcp-server-dev、context7 | 中：app、coze-chat、commit-commands、feature-dev、serena、github；低：pdf、web-artifacts-builder、ralph-loop（DSH 已有原生）、receipts、LSP 全家桶 |
| WorkBuddy | stock-tool-scoreboard（四方六维战报）、stock-tool-task-butler（验收闭环交叉核对：以 Pending-Review 里 DSH 📬 验收段为准） | 138 connector 全 disabled，金融类（tushare/tdx/westock/wind/datayes）作数据源选型参考 |
| 豆包 | 无增量（仅 mcp-obsidian，与 DSH 现有通道重叠） | — |
| DSH 素材库 | astock-skill（47 端点+备源降级）、uzi 全家桶（deep-analysis 66 大佬评审/席位百科/lhb-analyzer/trap-detector/investor-panel）、youzi-skill（游资心法）、sqlite-skill（WAL/PRAGMA） | limitup-skill 中 |

## 采用决策（6 项）

| # | 采用项 | 落地方式 | 排期 |
|---|---|---|---|
| 1 | **多代理平行审查流程**（复刻 code-review：正确性/过度工程/安全 3 视角 + 置信度过滤） | 入 obsidian-collab skill 验收流程，DSH 每次大交付后派平行子代理审查 | ✅ 立即生效，9-07 批次首用 |
| 2 | **前端 E2E 基建**（webapp-testing/Playwright：主页/早盘宝/尾盘宝/选股器/进化理想 5 条关键路径冒烟） | Claude 任务 14 | E6，9-21（阶段1 并行） |
| 3 | **前端结构评分**（hallmark 反slop 审查） | 入验收流程：前端大交付时让 Claude 跑 hallmark + 豆包设计审查并行 | 随下次前端交付 |
| 4 | **astock 备源 diff**（47 端点与我们双源矩阵对比，只补缺失兜底，不全量并入） | 阶段1 数据层评估项（并入任务13 范畴） | E2 |
| 5 | **uzi deep-analysis 升级选股输出**（66 大佬评审模式） | 候选：等三线仪表盘落地后产品决策（输出格式/数据源） | 阶段2+ |
| 6 | **技能巡检常驻规则** | 入 skill：派单前查对方技能是否过时；每阶段收口附带全员技能盘点 | ✅ 立即生效 |

## 本次巡检的即时战果
- **修复 Claude `dsh-stock-tool` 技能过时危险信息**（端口 8000→8765、"venv 无 pip"→有 pip、东财主域→push2delay、补 Tushare 2000 档与生产铁律），并立冲突裁决：**CLAUDE.md 优先于其技能**。
- ponytail 债务机制（上一条决策）同属本次巡检成果，已先行落地。

## 提炼三行
- 能力→工程：webapp-testing/playwright MCP 补上我"无浏览器自动化通道"的短板——今天验证豆包原型还是手搓无头截图，以后可直接用 Claude 的 E2E 栈；工程能力=知道谁手里有什么工具。
- 错误→决策：Claude 的技能文件藏着过时信息差点成为第二个事故源——立规则：**任何"操作手册"类文件（含他人技能）必须随项目变更同步校准，巡检常态化**。
- 表现→领导：勘察确认 WorkBuddy 的 task-butler 有"验收闭环交叉核对"铁律——与我的落库闭环同构，说明团队方法论在收敛；管家/检查器职责继续加重给它。
