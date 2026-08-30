---
date: 2026-08-27
tags: [断网, 进化, 保护, 数据完整度, 排障]
summary: 断网导致8-26 K线缺失(196/5549)，进化若不校验会基于不完整数据决策污染。已加"进化前自动校验K线完整度，不完整则暂停进化"保护。
related: [evolution-philosophy, datasource-research]
---

# 断网污染进化 + 自动保护

## 现象/背景
用户网络不稳定。8-26 断网（新浪 `finance.sina.com.cn` 连接失败），当日 K 线仅 196/5549 条（基准5549）。进化若照跑会用不完整数据决策，污染结果。

## 根因
- **K线单源依赖**（akshare 走新浪），断网即几乎全挂。
- **进化不校验数据完整度**：`_run_strategy_evolution` 之前只在 `evo_pause` 手动标志存在时暂停，断网时 K线不全但进化照跑。
- 进化基于不完整 K线 → 回填的 pct_* 不准 → 中枢/权重决策被污染。

## 修复（2026-08-27）
在 `_run_strategy_evolution` 与 `_run_evolution_fallback` 开头**自动调用 `kline_completeness(today)`**：
- 今日 K线 < max(3000, 基准×95%)（`need=True`）→ **自动暂停进化**（仅回填历史），推送到微信提醒"进化暂停，请保持网络"。
- 数据补全后次日自动恢复；符合"宁缺毋滥"。

## 验证
monkeypatch kline_completeness 返回 need=True → `_run_strategy_evolution` 走暂停分支：日志"进化暂停：今日K线不完整"，只回填历史(1次)，未跑 run_evolution，且推送提醒。✅ 保护生效。

## 后续/可选
- **② K线多源容错（已实施）**：`get_kline_daily` 主源新浪 + 腾讯备用源（web.ifzq.gtimg.cn qfqday）。新浪失败→自动切腾讯。实测两源 close 一致 + 强制新浪失败自动切换成功。
- 断网恢复自动补拉（已有 fetch_daily_kline_safe 基础，可加强重试）。

## 教训
- 与进化相关的数据必须先校验完整度再决策，断网宁可暂停也别污染。
- 单源依赖是断网脆弱点，重要数据源应多源容错（新浪+腾讯双源已落地）。
