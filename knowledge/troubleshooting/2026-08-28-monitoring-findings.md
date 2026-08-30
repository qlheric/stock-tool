---
date: 2026-08-28
tags: [监控, 排障, 概念板块, 进化兜底, daily_check, 去重, autoflush]
summary: 运行监控（11:00-12:00 采样）发现并修复 4 个新问题：①concept_board 行情停在 8-26（daily_check 的"进化记录兜底"8-27 卡 2.5h+ 未完成→排在后面的"概念板块刷新"未执行）；②进化兜底无"今日已进化"防重跑保护（21:00 无条件重跑全市场扫描）；③东财概念列表重复板块码(BK0706×2)+SessionLocal autoflush=False→UNIQUE 冲突；④腾讯 qt 10:38-10:40 超时/DNS 失败（当日新增新浪兜底已覆盖）。全部已修复上线。
related: [overview-datasource-fail, datasource-fallback-audit, datasource-research]
---

# 运行监控发现与修复（2026-08-28 上午监控窗口）

## 背景
用户要求监控一段时间找新问题。监控窗口 10:59-12:00（后台 10 分钟采样：健康/日志增长/新 ERROR/进程数）。发现 4 个问题，全部已修复并重启上线（11:06）。

## 问题与修复

### ① concept_board 行情停在 8-26（数据陈旧，用户可见）
- **现象**：概念板块页显示 8-26 行情；DB 里 concept_board 最新 trade_date=8-26（8-27 是交易日却无 8-27 行）。
- **根因链**：daily_check(21:00) 的步骤是顺序 _safe 执行——"概念板块刷新"排最后；8-27 21:18:47 进入"进化记录兜底"后长时间未完成（>2.5h），导致"概念板块刷新"从未执行。concept_backfill(15:30-22:00) 只补成员不刷板块行情。
- **修复**：①daily_check 重排——概念板块刷新/胜率回填前置，补缺/进化兜底后置；②手动补一次刷新（8-28 503 板块已入库）。
- **验证**：/concept/boards trade_date=2026-08-28，503 板块 ✅

### ② 进化兜底无防重跑（8-27 卡 2.5h+ 的根因）
- **现象**：8-27 21:18 "进化记录兜底"重跑整个进化链（record_daily_strategies 会**重扫全市场 5508 只 × 5 策略 ≈ 15min+** + 中枢 + 参数），而 20:05 主进化已完成（20:34:57 正常结束）。
- **修复**：`_run_evolution_fallback` 加守卫——evolution_round 已有今日轮次 → 跳过 record/提炼/中枢重跑，仅轻量回填（幂等）；兜底只在主进化失败/未运行时真正兜底。
- **注意**：今日(8-28) 21:00 daily_check 首次带守卫运行，需观察日志"进化兜底跳过"是否出现。

### ③ 概念入库 UNIQUE 冲突（东财重复板块码）
- **现象**：手动 run_concept_refresh 报 IntegrityError（BK0690 UNIQUE 冲突，事务整体回滚）。
- **根因**：fetch_concept_boards 504 个板块中 **BK0706 出现两次**（东财 clist 分页重复）；SessionLocal **autoflush=False** → 重复 add 同一 (concept_code, trade_date) 到 session，commit 时 UNIQUE 冲突。
- **修复**：concept_service 加 `_dedupe_boards`（按 concept_code 去重），update_concept_boards 与 update_concept_members 共用。
- **验证**：刷新后 503 个唯一板块入库，无冲突 ✅

### ④ 腾讯行情 10:38-10:40 短暂故障（验证当日兜底价值）
- **现象**：`实时行情失败: <urlopen error timed out>` ×2 + `getaddrinfo failed` ×2（10:38-10:40）；乐咕同时连接级故障（Max retries exceeded）。
- **结论**：当日新增的"指数腾讯兜底/实时行情新浪兜底/乐咕→快照统计"正好覆盖此故障窗口；10:56 重启后未再出现。**兜底改造被真实故障验证有效**。
- 附带：分钟线 quotes.sina.cn 10:41 单只失败（有 retry，轻微）。

## 监控方法（可复用）
- 后台 10 分钟采样：health / 进程数 / data+calc+sys 日志字节增长 / 新 ERROR 计数 / watchdog.log 尾部。
- 结论：12:00 前服务稳定（心跳 OK、无新 ERROR）；4 个问题集中在**晚间任务链**（daily_check 顺序与进化兜底），与实时接口无直接关系。

## 最终监控结果（10:59-12:00，6 次采样）
- 6/6 次 health=up；procs 恒为 4（2 服务 + 2 为 ai_aipartner 项目占用 8000 端口——再次验证端口迁移必要性）。
- **1 小时内 0 条新 ERROR**（data/calc/sys 全类别）；data 日志增长 43.9KB（心跳+分钟线+快照，正常节奏）。
- 结论：实时链路稳定；全部问题在晚间任务链（已修）+ 上午外源短暂故障（已覆盖）。

## 遗留观察项
- 今日 21:00 daily_check 首跑（带守卫+重排），观察：①"进化兜底跳过"日志 ②概念板块刷新是否执行 ③8-28 进化（20:05）与 20:30 启动的 Phase 1 迁移是否有冲突（均动 strategy_skill_weight——b19 风险节补充）。
- **协同点**：20:05 进化产生轮次 → 21:00 兜底守卫自动跳过 → 与 20:30-21:00 的 Phase 1 表重建天然错开，无冲突。
