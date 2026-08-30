---
date: 2026-08-28
tags: [终极进化, 五项深化, Optuna, empyrical, pandas-ta, 建仓验证, 决策]
summary: 用户重新定义终极进化=汇总所有板块独立进化(L1)中胜率达标策略的终极进化(L2)，并授权使用工具/助手。按推荐顺序完成5项深化：①L2达标板块组合汇总(qualifiers) ②Optuna贝叶斯参数进化(替换网格,10s,找到精细参数) ③empyrical绩效核验(sharpe/回撤/calmar) ④pandas-ta指标换库(MA/EMA/BOLL/MACD/OBV,0.0差值验证;KDJ/RSI/ATR保留通达信口径) ⑤建仓真实胜率验证闭环(realized 1/3/5日)。全部上线验证。
related: [independent-tactics, two-level-launch, plugin-research]
---

# 终极进化五项深化执行记录（2026-08-28 深夜）

## 用户重新定义（核心）
**终极进化 = 所有板块独立进化(L1)中"胜率达标"的策略组合，汇总而成的终极进化(L2)**；
两级架构即为此构建；终极策略建议应展示达标组合并给建仓档位；以真实数据验证逼近"神级投资专家"。
同时授权：可自行下载 GitHub 工具/插件、可用子代理/外部助手（claude 等，用户配合嫁接）。

## 五项深化（全部上线验证）

### ① L2 = 达标板块组合汇总
- `get_ultimate_strategy_plan` 增加 `qualifiers`：从 master_strategy 取 L1 达标行（强化/稳定、非全部、非 morning_dim、非独立战法），按策略挂到终极计划 items。
- 复盘文本增加"🎯 终极策略·达标板块组合汇总（N 个板块×策略达标）"。
- 当前 0 个达标组合（板块样本积累期，8 个稳定行均为策略级）——随板块样本达标自动出现。

### ② Optuna 参数进化（替换 PARAM_GRID 网格穷举）
- `strategy_evolve_params._evaluate_params` 提取回放评估；每策略 Optuna TPE 搜索（目标=-胜率-达标率/1000，与终极进化口径一致；样本<min_samples 剪枝；试验数 10-40 受样本约束）。
- 失败自动回退网格穷举（优化器只探索，不改回放/核验链路——守卫）。
- 实测 10s 完成；找到网格覆盖不到的精细参数：超跌反弹 RSI 30→23（胜率46.8%）、回踩低吸 回踩距 0.03→0.0276（胜率54.6%）。

### ③ empyrical 绩效核验
- `_perf_metrics`：策略已回填 1 日收益样本 → sharpe/sortino/最大回撤/calmar/年化（样本<10 返回 None）。
- 挂到终极计划 items.perf + 复盘文本 [夏普/回撤/年化]。5 策略带指标（如超跌反弹 夏普1.76/年化221%，morning/tail 负值——诚实数据）。

### ④ pandas-ta-classic 指标换库
- 换：MA(sma)/EMA(sma=False 首值种子)/BOLL(ddof=1 通达信样本标准差)/MACD(ta.ema 组装)/OBV。
- **保留自实现（通达信递归 SMA 口径，pandas-ta 无对应）**：KDJ（用户指定）/RSI/ATR/量比。
- **验证：600519 真实 737 根 K 线，新旧全部指标最大差值 0.0（完全一致，无回归）**。

### ⑤ 建仓真实胜率验证闭环（D6②）
- `_realized_winrates(db, stype, board=None)`：策略（可限板块）已回填真实 1/3/5 日胜率/均收益——终极策略建议建仓后"实际表现"用真实数据验证。
- 挂到 items.realized + qualifiers.realized（板块级）+ 复盘文本"✅建仓验证 1日X%/3日X%/5日X% (n=N)"。
- 9 策略带验证（如 morning 1日47.5%/3日53.3%/5日55%）。

## 守卫（全部遵守）
- 优化目标口径=3日胜率≥55%/达标率≥40% 不变；试验数受样本约束；优化器只探索不改回放/核验链路；指标换库 0 差值验证后才上线。

## 产出脚本（可复用）
- `backend/scripts/verify_indicator_swap_20260828.py`（指标一致性验证）
- `backend/scripts/verify_ultimate_qualifiers_20260828.py`
- `backend/scripts/gen_report_20260828.py`（报告生成）

## 后续（登记 schedule.md）
- D1续：Phase4 按板块回放参数搜索、Phase5 全量 pytest
- D3：industry 选股补板块权重
- D6①：tail_dim 维度进化（仿 morning_dim）
- D7：watchdog 调度器活性检查
