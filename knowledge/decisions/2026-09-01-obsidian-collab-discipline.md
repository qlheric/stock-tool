---
date: 2026-09-01
tags: [协作, Obsidian, 记录纪律, skill]
summary: 老大指令——总结 Obsidian 协同工作法并实时更新 skill；确立"记录即真相"核心铁律、动作→落库闭环清单、一致性铁律（双同步/状态词/联动文件）、三案教训（schedule.md 滞后、两处 config 漏标 ✅）。
---

# Obsidian 协同工作纪律（2026-09-01，老大指令）

## 指令原文要点
1. 结合 Obsidian 工作，**所有该做的事不要忘记**——否则其他员工会误判或不知道工作进度。
2. 把"如何通过 Obsidian 进行协同工作"总结出来，**实时更新 skill**。

## 落实
- `~/.dsh/skills/obsidian-collab/SKILL.md` 升级 **v2**：新增「§5 动作→落库闭环清单」「§6 一致性铁律」「§7 三案教训」，明确"任何动作完成后必须落库才算闭环"。
- **实时更新铁律（老大 9-01 强化）**：凡与协同工作相关的内容——新流程、新约定、新坑、新路径、角色行为变化——**当次会话内立即更新 skill**，不等收尾、不积累；重大项同步记本 decisions。

## 核心铁律：记录即真相
其他 AI 只读记忆库判断我的工作——**没落库 = 在他们眼里没发生**。三类必落动作：部署（schedule.md+Tasks+归档）、验收（agent config ✅ 行+报告批注+Tasks）、派单（config+Tasks）。

## 三案教训（8-31~9-01 实录）
1. **D9 部署后 schedule.md 未更新** → WorkBuddy 按规则判"逾期"上报老大。
2. **评分器 v2 验收后 workbuddy config 未标 ✅** → wb 09:03 报告催验收。
3. **豆包终审验收后 doubao config 未标 ✅** → 8-31 终版战报显示"1 项待闭环"。

## 一致性铁律（联动文件）
- 双同步：仓库侧 `G:\workagent1\stock-tool\knowledge\` ↔ Vault `01-Projects/Active/stock-tool/knowledge\`，任一侧新增/变更立即镜像（9-01 已修复 uv-sync/design-canvas 两篇缺口）。
- schedule.md 三联动：schedule.md ↔ 仓库镜像 ↔ 代码 `jobs.py._DUE_ITEMS`。
- 验收口径权威 = Tasks.md「分工派单」✅ 标记，与 agent config ✅ 行同刻落笔。
- 状态词用 `done`/`pending` 关键字（WorkBuddy 扫描器判定依据）。
- knowledge/ 新增文件 → 双 INDEX 登记。
