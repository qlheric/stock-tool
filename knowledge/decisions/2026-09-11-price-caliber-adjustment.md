---
date: 2026-09-11
from: DSH
type: 决策记录
project: stock-tool
tags: [复权口径, 数据红线, 因子, 收益率]
---

# 决策：价格复权口径（数据红线 · 影响全部因子/回测结论）

## 一、结论（唯一权威表述，2026-09-11 实测定案）

> **`kline_daily.close` 是「前复权快照（≈2026-07-20 之前）+ 之后裸价增量追加」的混合序列。**

**反例（可复现）**：`301237.SZ`
- 2026-08-31 `close` = **54.66**
- 2026-09-01 `close` = **38.80**（裸价"跌" −29.0%）
- 同日 `pct_chg` = **−1.2723%**、`pre_close` = **39.30**（**已做除权调整**）

⇒ 同一条记录里 `close` 与 `pct_chg/pre_close` 属于**不同口径**；跨除权日用 close 比值会造出**假暴跌**。
切点依据：`Drafts/2026-09-11-adj-factor-crosscheck-claude.md:361-366`、`knowledge/decisions/2026-09-11-winrate-methodology.md:70,90-92`。

## 二、操作铁律

1. **收益率一律用 `Π(1+pct_chg/100)` 累计净值比值**；**禁止** `close[t+w]/close[t]-1`。
2. **绝对价格不可作因子/阈值**（跨切点失效）；确需价格时必须**分段处理**或以净值重建。
3. `adj_factor` **398.7 万行恒 1.0 是死列 ≠ 已复权**（此前多份报告据此断言"入库源已前复权"，全部作废）。
4. **跨切点（≈2026-07-20）**的任何回测/止损逻辑都要单独排查（止损是否因除权跳空误触发，仅 ≤切点成立）。

## 三、连带更正（本轮已贴更正注，共 8 处）

`Pending-Review/2026-09-10-e2-factor-batch-4factors-claude.md:76` ·
`Pending-Review/2026-09-11-factor-factory-v1-claude.md:44` ·
`knowledge/decisions/2026-09-11-winrate-methodology.md:51` ·
`01-Projects/Active/stock-tool/Tasks.md:161` ·
`02-Agents/cb-worker/skills/stock-tool.md:51` ·
`Dispatch-Queue/20260911-0125-claude-production-integration-spec.md:111` ·
`Dispatch-Queue/20260910-2335-claude-backtest-factory-v1-addendum.md:37` ·
`Pending-Review/2026-09-11-integration-step1-claude.md:72` + `Drafts/2026-09-11-integration-step1-claude.md:84,101`

## 四、临时裁定（老大可推翻）

**选 A（含切点的精确表述）**：按本文件第一节表述入库，**不对历史段单独定性**为"未复权"——
防止把 2023-08~2026-07-20 的**前复权段**一并误伤为裸价。
（B 案"只写禁用 close 比值、不对历史段定性"作为兜底保留，若日后证实切点前也不连续则改判 B。）


## 五、附裁定（2026-09-11 21:5x · 老大「按你建议的来」）

**A. `stock_basic.industry / market / list_date` + `float_share` ⇒ 必须补源（第一优先）**
- 实测：四列 **5,561/5,561 全空 / 全 0**（`float_share` 非零行 = 0）。
- 它们是**行业中性化 / 纯市值中性化 / 次新股分层 / 换手率·特质波动率**的共同前置；今天两份报告（`0100`、`2335`）都卡在这里。
- 数据源建议：`industry`/`market`/`list_date` ← tushare `stock_basic`（或 akshare `stock_individual_info_em`）；`float_share` ← tushare `daily_basic`。
- **补源完成前**：凡需要它们的分析**必须显式标注「缺源 · 未做中性化」**，不得静默跳过。

**B. `adj_factor`（398.7 万行恒 1.0）⇒ 正式列为「不可用死列」，写死口径**
- 它**无法修复**（数据源不提供真值）→ 不再尝试修它。
- **禁止**任何地方再引用 `adj_factor` 做复权/还原（今日已有一张派单这么写过，见更正注）。
- 复权需求的唯一正解 = 本文第一节：`Π(1+pct_chg/100)` 累计净值。

**C. 口径切换时点**：以「全量重算完成」的时刻为界，公告历史 `pct_*` 已统一到新口径（详见派单 `20260911-2150-claude-caliber-remaining-and-recompute`）。
