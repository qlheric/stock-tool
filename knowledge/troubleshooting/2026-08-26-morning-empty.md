---
date: 2026-08-26
tags: [早盘宝, 排障, 权重淘汰]
summary: 早盘宝 8-26 推送为空。根因=早期批次污染胜率致 morning 被 master 判淘汰，独立功能被通用淘汰误伤。
related: [morning-evol-rebuild]
---

# 早盘宝推送为空（morning 权重被误淘汰）

## 现象
8-26 9:26 早盘宝生成 0 只，锁定空结果，无推送。日志：`morning 策略权重 <0.5 被中枢淘汰，今日无结果`。

## 鉴别（vs 错过窗口）
- 错过窗口：显示 `missed`（9:25-9:45 未生成）。
- 进化误杀：日志"权重 <0.5 被中枢淘汰"，且实际**采集了竞价数据**（scanned=5517, qualified=602, 初选30只），只是末环被清空。核对 strategy_evolution 是否被早期批次污染胜率。

## 根因
1. morning_pick 早期批次（8-14:20% / 8-17:52条:40%）污染胜率 → 全样本 42.7%。
2. general master 对 morning 判淘汰(0.3<0.5) → apply_evolution_weight 整组清空（早盘宝是独立功能，不该被总策略淘汰误伤）。

## 修复
- `allow_elimination=False`（早盘宝独立，不整组清空）。
- 胜率基准从 8-19 起重算（剔除早期污染）。
- 竞价能力维度独立进化（morning_dim:）。

## 关键
- **不要**用"错过窗口"对待，也不用盘中快照补（宁缺毋滥）。
- 早于 8-19 的 morning 记录已备份 `data/backup_morning_pre_0819.json` 可回滚。

## 已建立的监控（2026-08-26）
- 新增调度任务 `evolution_check`（工作日 09:20，早盘宝前）→ `job_evolution_check`：
  - 核验 evolution_skill 里 morning 状态，若仍"淘汰/权重<0.5"推送**告警**到微信，否则推送**正常确认**。
  - 首次触发验证：PushPlus 微信收到"⚠ 早盘宝进化告警"（morning 震荡 淘汰/0.3）。
  - 作用：今晚 20:05 进化修正后，明早核验能确认 morning 是否已从"淘汰"回到正常，避免再次漏推送不自知。
