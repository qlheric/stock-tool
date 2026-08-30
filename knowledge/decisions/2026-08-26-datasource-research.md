---
date: 2026-08-26
tags: [数据源, 概念板块, 板块映射, 两级架构, 调研]
summary: 调研GitHub A股数据工具。结论：概念板块行情/成分股 akshare 已能拿(东财同源)；真正缺口是"个股→多概念板块映射"；最值得引入的是东财 slist(参考 simonlin1212/a-stock-data)，levistock 做多源冗余可选。
related: [two-level-arch, evolution-philosophy]
---

# 数据源工具调研 + 概念板块映射缺口（2026-08-26）

## 背景
用户提示 GitHub 有可直接用的 A 股数据工具。调研评估对 stock-tool 适用性，重点看能否补两级架构"板块内单独进化"最需要的概念板块数据。

## 调研结论（subagent + 交叉验证）

### 候选项目去重
`37cat / clear230114 / simonlin1212` 的 `a-stock-data` 是**同一项目**（Simon Lin）的 fork，只看 `simonlin1212`(9.2k★)。另一独立候选=`fleetinglife/levistock`(68★,轻量SDK)。

### 能力对照（两级架构最需要）
| 能力 | levistock | simonlin1212/a-stock-data | **akshare(现状)** |
|---|---|---|---|
| 题材板块→当日涨幅(全量) | ✅ sector_em(concept) | ⚠️仅行业排行 | ✅ stock_board_concept_name_em |
| 题材板块→成分股 | ✅ sector_stocks_em | ⚠️需推导 | ✅ stock_board_concept_cons_em |
| **个股→所属多个题材板块**(核心缺口) | ⚠️概念需反向迭代 | ✅ 东财 slist 一次拿全 | ❌ 只有行业(f100) |

### 项目实际数据缺口（已核对）
StockBoard 共 **147 个行业**、5816 只映射，但 **"AI/算力/半导体/芯片/人工智能/机器人/数据要素" 全部 0 个板块** —— 题材概念板块完全缺失（新浪行业覆盖不了），证实审计判断。

### 关键结论
1. **概念板块行情涨幅 + 成分股**：alxa re 标准函数已能拿（东财 `m:90+t:3` 同源）——外部项目**非必须**。
2. **真正缺口 = 个股→所属多概念板块映射**：akshare 缺，`simonlin1212` 封装的东财 `slist` 最直接补（一个请求/股，省去迭代数百概念板块）。
3. **集成建议**：
   - **东财 `slist` 个股→概念板块映射**：最值得落地，作为两级架构 Phase 0 数据基础（做成 collector + `stock_concept` 表：symbol→概念板块集合+当日涨幅）。
   - **levistock**：仅 requests+tqdm、无鉴权，做**多源冗余（痛 B）**可选——财联社/开盘红的情绪/历史板块成分股(含 chg_1d/5d/20d)是 akshare 没有的，可反哺进化回填。但概念板块行情与 akshare 重叠，非必须。
   - `simonlin1212/a-stock-data` 整体不引入（prompt-skill 形态、依赖 mootdx 需国内IP+较重），只借它的 `slist` 代码片段。

### 引用
[simonlin1212/a-stock-data](https://github.com/simonlin1212/a-stock-data) · [fleetinglife/levistock](https://github.com/fleetinglife/levistock) · [levistock sector_em.py](https://github.com/fleetinglife/levistock/blob/main/levistock/sector/sector_em.py)；akshare 概念板块 `stock_board_concept_name_em`/`cons_em`（同源东财）。

## 已落地（2026-08-26）
- 选 **东财 `push2delay.eastmoney.com`**（延迟行情服）自实现 clist 直连，**不依赖 akshare**（其概念接口当前环境失败）。
- 模型：`concept_board`（概念板块）+ `concept_member`（板块→成分股）。
- 服务：`concept_adapter.py` / `concept_service.py`；API `/api/v1/concept/*`；每日 21:00 daily_check 自动刷新。
- 实测：boards=504、members(券商55/超导19)成功。
- ⚠️ 主域 `push2` 被 IP 风控断开（连续6次全败），**必须用 push2delay**。

## 下一步（候选）
- **分批增量补全（2026-08-26已做）**：`concept_backfill` 每30分钟(15:30-22:00)补一批20板块，跳过已采(增量)，温和速率(0.8s间隙)防封，直至覆盖全部504个。8-28 前自然补全，减轻当天任务量。
- **已验证触发（17:30）**：定时任务准时执行，20板块/2361成员入库，覆盖45→61。日志在 data-YYYYMMDD.log。
- 全量覆盖后，反向映射"个股→所属概念"即可用（供两级架构板块内进化）。
- 随 8-28 两级架构 Phase 0（统一口径）一起做。
