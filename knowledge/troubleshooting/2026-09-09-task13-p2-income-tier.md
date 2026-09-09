---
date: 2026-09-09
tags: [排障, task13, tushare, IC, 外部API假设, 验收纪律]
summary: task13 P2 为省配额把 income 改为"按 period 批量拉全市场"，实测本账号档位必填 ts_code → comp_type 全降级 1 → 金融股污染 IC；双面教训（改码前等价实测 + 验收亲验覆盖外部依赖）
related: [2026-09-09-task13-ic-prep-claude, 2026-09-09-1505-claude-ic-comp-type-fix]
---

# task13 P2：income「period 批量」假设不成立（外部 API 能力必须实测）

## 现象

DSH 跑 IC 批次（`python -m scripts.fetch_financial_factors --limit 300`，2026-09-09 14:42）时：

```
app.collectors.tushare_adapter.income_comp_type_map: 必填参数, ts_code（0.5s 后重试 ×3）
→ 数据源调用最终失败 ... income_comp_type_map: 必填参数, ts_code
→ income 批量拉 comp_type 失败，退化为默认 1
→ 财务因子拉取：样本池 300 只，comp_type 覆盖 0 只
```

## 根因

- task13 首批交付 P2 整改（Claude）：为省 tushare 配额，把"逐股 `income(ts_code)` 取 comp_type"改成"`income(period=最近报告期)` 批量拉全市场"——**假设 tushare income 支持 period 全市场拉取**。
- **实测本账号（2000 积分档）income 接口 `ts_code` 为必填，period 全市场不成立** → `income_comp_type_map` 恒失败 → 代码走降级分支 `comp_type_map={}` → 全部行 `comp_type=1`。
- 后果：金融股（comp_type≠1，银行/券商/保险）被误当非金融 → `debt_to_assets`（银行负债率天然高）/ `grossprofit_margin`（银行毛利无意义）两因子的 IC 会被污染。
- fina_indicator 数据本身（300 只 / 4169 行）拉取成功、落库正确，仅 comp_type 列失真。

## 修复（派单 20260909-1505-claude-ic-comp-type-fix，due 9-09 16:00）

1. 恢复逐股 `income(ts_code)` 取真实 comp_type（task13 首单实测可用路径）——**正确性优先于省配额**；
2. 修正后 DSH 复核 → 重跑 fetch（upsert 覆盖 comp_type）→ `ic_check_financial` 出表。

## 双面教训（必须进 skill/记忆）

1. **改码侧（Claude）**：重构省成本的前提 = 等价验证通过——把"已验证的逐股路径"改成"假设的批量路径"前，必须先实测接口能力（批量/字段/限频）。已要求回写 memory 踩坑区。
2. **验收侧（DSH，自己的账）**：验收亲验要覆盖**关键外部依赖的真实调用**——P2 的单测 23 过全是 mock/单元级，没真调一次 tushare 验证 period 批量。**通则：涉及外部 API 能力假设的改动，验收必须加一次真实调用验证**（等同"阈值类任务必须回放校准"的位置）。
3. **通用坑**：tushare 各接口的"是否支持全市场批量/字段可选"由**积分档位**决定，文档描述 ≠ 本账号能力，一律实测定案。
