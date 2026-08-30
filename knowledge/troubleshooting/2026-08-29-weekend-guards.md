---
date: 2026-08-29
tags: [周末, 非交易日, 交易日守卫, is_trade_day, 排障]
summary: 用户提醒 8-29/8-30 为非交易日（周末），无股票数据只有新闻。核查发现三个"每日"任务缺交易日守卫：①concept_backfill 周末会写周末日期的陈旧概念数据 ②daily_check 的进化兜底周末会因 K线=0 误报"进化暂停"+微信告警 ③概念刷新同①。已全部加 is_trade_day 守卫并重启；is_trade_day 验证正确（8-28 True/8-29 False/8-30 False/8-31 True）。
related: [scheduler-stall]
---

# 非交易日（周末）任务守卫修复（2026-08-29）

## 背景
用户提醒：8-29/8-30 周末无行情数据，只有新闻。核查每日任务的交易日守卫，发现 3 个缺口。

## 缺口与修复（已上线）
1. **concept_backfill（15:30-22:00 */30，每日）**：无 is_trade_day 守卫 → 周末会拉取周五收盘概念数据并写 trade_date=8-29/8-30 的"周末日期"行（数据污染/观感错乱）。
   - 修复：`_run_concept_backfill` 开头加 `if not is_trade_day(): return`。
2. **daily_check（21:00，每日）的进化兜底**：`_run_evolution_fallback` 周末时今日 K线=0 → kline_completeness need=True → 误报"进化暂停（数据不完整）"+ **微信告警骚扰**（每周末一次）。
   - 修复：`_run_evolution_fallback` 开头加 `if not is_trade_day(): return`（非交易日无当日选股，无需兜底）。
3. **概念板块刷新**（daily_check 内 `_run_concept_refresh`）：同 ①。
   - 修复：加 is_trade_day 守卫。

## 已确认安全的每日任务
- heartbeat 数据完整性检查：`is_trade_day(today) and now.time()>=15:30` 已有守卫 ✅
- indicator_refresh：已有守卫 ✅
- fix_kline_gaps（补缺）：按交易日历驱动，周末不会把 8-29 当缺失交易日 ✅
- news_flash/消息闭环：新闻数据周末正常（保留）✅
- due_reminder/cleanup/backup：周末正常 ✅

## 验证
- `is_trade_day`：8-28(五)=True / 8-29(六)=False / 8-30(日)=False / 8-31(一)=True ✅
- 重启上线；概念表无 8-29 数据（backfill 15:30 起，尚未执行，修复后跳过）
- 8-31（周一）起所有交易日任务恢复正常，晚间进化正常
