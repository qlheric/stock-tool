---
date: 2026-08-30
tags: [Tushare, D9, 数据源, 积分, 限频, 交叉校验, 估值]
summary: Tushare Pro 接入实测（用户 8-29 注册免费档 120 积分）：免费档四接口可用但全部 1次/小时限频（官方频次表 50/分钟不适用于免费档）；2000 积分=200元/年（一年有效不消耗）解锁财务因子。落地：tushare_adapter 扩展（trade_cal/stock_basic/daily/daily_basic/财务预留）、交易日历 Tushare 兜底、探针脚本；每日交叉校验方案（新股捕捉/估值补强）定为 P1。
related: [commander-playbook, datasource-fallback-audit]
---

# Tushare 接入实测与档位记录（2026-08-30 D9）

## 实测结果（用户 token，120 免费积分）
| 接口 | 结果 | 真实限频（实测） | 用途 |
|---|---|---|---|
| trade_cal | ✅ 31 行 | **1 次/小时** | 交易日历兜底（新浪失败时） |
| stock_basic | ✅ 5551 行（与本地一致） | **1 次/小时** | 新股捕捉交叉校验（每日一次） |
| daily（非复权日线） | ✅ 20 行 | 1 次/小时（推断） | 多源容错备胎 |
| daily_basic（PE/PB/市值/换手，一次全市场） | ✅ 20 行（单股）；支持 trade_date 全市场 | **1 次/小时** | 估值因子交叉校验（每日一次） |
| fina_indicator / income | ❌ 无权限 | — | 需 2000 积分 |

## 关键结论
1. **免费档全部 1 次/小时**——官方频次表（120 分=50 次/分钟）不适用于免费档；
   免费档只能做"每天一次"的校验类调用，不能批量回填/逐股循环。
2. **2000 积分 = 200 元/年**，一年有效、不消耗不扣减、到期需续费；
   200 次/分钟/接口，10 万次/天/接口 → 解锁财务三表与指标，才具备批量能力。
3. 适配器全局节流 61s 是防御性的；真正的约束是每小时配额，调用方须按"每日≤1 次"设计。

## 已落地
- `backend/app/collectors/tushare_adapter.py` 扩展：trade_cal/stock_basic/get_stock_list/daily_basic/daily + fina_indicator/income 预留（升级自动解锁）+ `get_adapter()` 单例
- `app/utils/trade_calendar.py`：新浪日历失败 → Tushare 兜底（每日最多一次，符合 1/h 限制）
- `scripts/tushare_probe.py`：手工探针（注意同接口 1 小时内勿重复跑）
- `tests/test_tushare.py`：纯逻辑+配置测试（**不打网络**，防止烧配额）
- token 存 `.env`（gitignore 保护，不入库）

## P1 待办（每日交叉校验，一次/天符合限频）
- 股票列表刷新（21:05）后对比 stock_basic 与本地，捕捉 EM 漏掉的新股
- 每日盘后用 daily_basic(trade_date) 全市场估值与本地 valuation_daily 对账（差异>阈值告警）
