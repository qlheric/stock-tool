---
date: 2026-08-26
tags: [记忆库, 长期记忆, 架构]
summary: 建立项目级 knowledge/ 长期记忆库（决策+排障+进化依据），结构化合 INDEX 索引，skill 包裹供 AI 自动加载检索复用。
related: [two-level-arch, morning-evol-rebuild]
---

# 长期记忆库设计

## 需求
项目持续扩大，需满足两类可 AI 检索的积累：
- **数据内容**：进化样本、板块/策略/因子权重、参数、胜率、排障案例、架构决策。
- **思考过程**：为何这样选（决策理由）、踩坑、进化依据。

## 现状记忆载体（分散、无统一检索）
skill(SKILL.md 运维手册) / briefs(b*.md 迭代记录) / logs(*.log 运行日志) / strategy_knowledge(战法展示面)。

## 方案：knowledge/ 目录 + INDEX + skill 包裹
```
G:\workagent1\stock-tool\knowledge\
  INDEX.md                    # 总索引：类别/主题/关键词→文件，AI 检索入口
  decisions/                  # 决策与架构（含思考过程）
  troubleshooting/            # 排障案例（现象→根因→修复）
  evolutions/                 # 进化依据/理由
```
原则：每条带 frontmatter(`date/tags/summary/related`)；INDEX 维护主题→文件映射；skill 加"记忆库"节（记录格式+检索方式）；与进化轮次融合（进化事实存 DB，记忆库存"为什么"）。

## 落地
已建 `knowledge/INDEX.md` + 3 个 decisions 归档 + 排障/进化依据文件。skill 加记忆库节。约定：新排障/新决策后按模板追加到 knowledge/ 并更新 INDEX（agent 顺手完成）。

## 与现有表关系
`strategy_knowledge` 保留（用户展示战法）；`knowledge/` = AI 决策-学习记忆；`strategy_evolution`/`evolution_round`/`strategy_skill_weight` = 结构化数据记忆。
