---
date: 2026-08-30
tags: [D8, 投资理论落地, 情绪闸门, 波动率目标, 移动止损, 期望值, E(R), R-multiple]
summary: D8 投资理论落地批次全部完成：①早盘宝情绪闸门（冰点/退潮不选股）②momentum 12-1 月动量（8-29 已上线）③波动率目标仓位+T+1 约束 ④止损 ATR 分档+吊灯移动止损 ⑤R 记录落库+E(R) 期望值进化评估（负期望强制观察）。新增 18 个测试，全量回归后随 D9 部署。
related: [investment-theory-study, morning-dim-dispatch-lost, commander-playbook]
---

# D8 投资理论落地执行记录（2026-08-30）

> 依据 decisions/2026-08-29-investment-theory-study.md（DSH 子代理研究 + claude 交叉验证），
> Top5 P0 全部落地。主线：**少亏 > 选股**——每一项都是"亏钱轻仓空仓、破位快止损、让利润奔跑"的机械实现。

## 各实现明细

| # | 项 | 实现 | 测试 |
|---|---|---|---|
| ① | 早盘宝情绪闸门 | `morning_service._emotion_gate`：calc_emotion 的 emotion_phase ∈ {冰点,退潮} → 返回 status=emotion_blocked（不选股+原因文案）；情绪服务异常放行不阻断。前端 MorningPage 新增闸门展示 | test_morning_emotion_gate.py 4 用例（冰点/退潮拦截、震荡回暖高潮放行、异常放行） |
| ② | momentum 12-1 月 | 8-29 已上线：收益区间 [T-250, T-20]，剔除近 20 日反转污染 | 8-29 四场景验证 |
| ③ | 波动率目标 + T+1 | `market_environment_service` 输出 realized_vol（上证 20 日收益 std）；`suggest_position` 新增 market_vol → 仓位×min(1, 2%/实际波动)；pct_chg≥涨停-0.5% → 提示+仓位减半。tail 已接 market_vol | test_position_vol.py 7 用例 |
| ④ | 止损分档 + 移动止损 | `calc_price_levels(horizon)`：ATR 倍数 short1.5/short_mid+mid2/mid_long2.5/long3，20日波动>5% 自动放宽一档(上限3.5)；`stop_loss_service.chandelier_stop`（HH22−3×ATR22 纯函数）+ `update_trailing_stops`（只上移不下移，stop_base 兜底），check_alerts 扫描前调用；tail 止损规则启用 trail_type=chandelier；get_signal 透传 horizon（tail=short_mid） | test_stop_loss_trail.py 4 用例 |
| ⑤ | R 落库 + E(R) | strategy_evolution 加 entry_price/stop_price/risk_pct/r_1d 四列（迁移脚本，336 行备份）；record_daily_strategies 对 morning/tail 用 `_risk_fields` 提取入场/止损/风险%；backfill_evolution 回填 r_1d=pct_1d/risk_pct；refine_skills 计算 E(R)=胜率×平均盈利R−败率×1R（r_1d 样本≥5），**负期望强制降为观察**（只降不升，E(R)≥0.15 判强化待回测固化） | test_evolution_expectancy.py 3 用例 |

## 设计取舍（宁缺毋滥）
- E(R) 只做"负期望降权"，不做"正期望升权"——升权判定等真实数据积累后回测固化。
- 情绪闸门取最近可用情绪（9:26 时=昨日收盘情绪），次日情绪未修复即拦——保守优先。
- 移动止损保留初始止损为下限（stop_base），吊灯只上移，两端都少亏。
- 波动率目标用市场级（上证）而非个股级——避免 5551 只逐股计算，且符合 Moreira & Muir 的市场级口径。

## 部署状态
- 全量回归（隔离测试库）通过后随 D9（Tushare 适配器+日历兜底）一起部署；部署后周一 8-31 交易链自动启用。
