---
date: 2026-08-28
tags: [插件调研, GitHub, 依赖选型, rich, pandas-ta, empyrical, Optuna, 决策]
summary: 三线并行调研 GitHub 优秀插件（A线 Agent本体可视化 / B线 股票分析指标 / C线 进化优化）后给出分级推荐：立即武装 rich+pandas-ta-classic+empyrical-reloaded+Optuna；延后观察 vectorbt/statsmodels/textual/MCP servers/alphalens-reloaded；其余（TA-Lib/backtrader/多数据源库等）判定为重复或过度不引入。调研只读，安装范围以用户确认为准。
related: [mem0-evaluation, datasource-research]
---

# GitHub 插件调研：本体可视化 / 指标 / 进化三线推荐清单（决策）

## 背景
用户要求调研"github上优秀的插件"，能帮助 Agent 本体（侧边栏/可视化等待）或项目功能（进化/股票分析），"有帮助下载下来武装咱们本体"。三线并行调研（全部只读，未下载未安装，结论归档于此），实际安装范围以用户确认为准。

## 评估基准
本地离线、Python、轻量不过度、能真正增强功能（与 Mem0 评估同一套标准）。

## 三线调研结论

### A线 Agent 本体（终端/进度/面板）
- **rich**（Textualize/rich）：轻量纯 Python，终端美化 + `rich.progress` 进度条，配合已装的 tqdm。**立即武装**。
- **textual**：TUI 应用框架，可做监控面板；WeChat 推送已覆盖告警，属锦上添花，**延后观察**。
- **MCP 官方 servers**（filesystem/memory/fetch）：需评估与 DSH 的集成方式，**延后观察**。
- 跳过：zellij/tmux（终端复用器非库）、bubbletea（Go）、crewai/autogen（Agent 框架重复）、opencode/aichat、Claude Code 面板（不兼容 DSH）。

### B线 股票分析（指标/回测/绩效）
- **pandas-ta-classic**（xgboosted fork，活跃维护）：纯 pandas、284+ 指标、无编译，替换/扩充自实现 MA/MACD/RSI/BOLL；**KDJ 及国产量化逻辑保留自实现**。**立即武装**。
- **empyrical-reloaded**（stefan-jansen fork，活跃）：轻量纯 Python 绩效库（sharpe/sortino/最大回撤/calmar/年化收益/alpha-beta），直接增强进化绩效核验与终极策略建议。**立即武装**。
- **vectorbt**：向量化回测 + numba JIT，超快参数网格扫描；但 numba 依赖与数组式 API 集成成本需评估，**延后观察**。
- **alphalens-reloaded**：因子有效性验证（IC/分位数收益/分层单调性/换手），有真实价值但需标准因子面+收益序列的独立分析管线，**进阶/延后**。
- 跳过：TA-Lib（C 依赖、无 KDJ、对我们已覆盖指标偏重复造大轮子）、backtrader/bt/pyalgotrade（完整框架过度工程、部分弃维护）、tushare/efinance/adata（与 akshare+东财直连+push2delay 大量重复）、baostock（多源容错已做，低优先级）、pyfolio（图表重依赖，数值部分 empyrical 已覆盖）。

### C线 进化优化（参数/环境）
- **Optuna**：🥇 替换 PARAM_GRID 网格搜索，TPE/CMA-ES 采样 + MedianPruner 早停，objective=历史回放 3日胜率/年化。**立即武装**（集成按 b19 节奏排期，不赶 8-28 启动）。
- **statsmodels**：🥈 MarkovRegression 估计牛/熊/震荡 regime，替代规则式 market_environment 判断；现规则式可用，**延后观察**。
- **pygad**：观察（权重是离散档位 1.3/1.0/0.8/0.3，统计分组更合适）。
- 跳过：Prophet（CmdStan 重）、riskfolio-lib（样本~20 不够）、DEAP、scikit-optimize（已死）、BayesianOptimization、hyperopt；cvxpy 延后（未来仓位分配）。

## 守卫（进化类工具引入时强制）
1. 优化目标必须与现有口径完全一致：3日胜率≥55% / 年化80%（历史回放口径）。
2. 试验数受样本约束（样本≥20 且 K线完整才跑）；沿用 kline_completeness 自动暂停。
3. 优化器只做"探索"，不改变回放/胜率核验与权重重算链路；搜索失败不降级数据质量。

## 推荐安装清单（待用户确认后执行）
- 立即：rich、pandas-ta-classic、empyrical-reloaded、Optuna（装入 backend/.venv）
- 延后观察：vectorbt、statsmodels、textual、MCP servers、alphalens-reloaded
- 不引入：上列"跳过"项

## 结论
**已按用户确认于 2026-08-28 安装 4 个核心包并全部冒烟通过**（rich 15.0.0 / pandas-ta-classic 0.6.52 / empyrical-reloaded 0.5.12 / optuna 4.9.0，装入 backend/.venv；踩坑与导入名见 troubleshooting/2026-08-28-plugin-install.md）。延后观察项与集成代码按 b19 节奏排期，不干扰 8-28 20:30 两级架构启动。
