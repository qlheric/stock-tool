---
date: 2026-08-28
tags: [插件安装, venv, pip, pandas-ta-classic, empyrical, 冒烟验证, 踩坑]
summary: 4个新插件（rich/pandas-ta-classic/empyrical-reloaded/optuna）安装+冒烟验证完成。踩坑：项目 venv 无 pip 需 ensurepip 引导；pandas-ta-classic 导入名是 pandas_ta_classic 而非 pandas_ta；empyrical-reloaded 缺 pytz 依赖需手动补装。
related: [plugin-research]
---

# 插件安装踩坑：venv 无 pip / 导入名差异 / pytz 缺失

## 现象与处理
1. **venv 无 pip**：`backend/.venv/Scripts/python.exe -m pip install ...` 报 `No module named pip`。
   - 修复：`python -m ensurepip --upgrade` 引导安装（pip 26.1.2）。项目 venv 创建时未带 pip，之后任何 pip 操作前先确认。
2. **pandas-ta-classic 导入名**：PyPI 包名 `pandas-ta-classic`，但**导入名是 `pandas_ta_classic`**（不是原版 pandas-ta 的 `pandas_ta`）。
   - 用法：`import pandas_ta_classic as ta; ta.sma(close, length=5)`；指标数据不足时返回 None（如 12 根数据算 length=14 的 RSI），需保证数据长度。
3. **empyrical-reloaded 缺 pytz**：pip 装完 empyrical 后 `import empyrical` 报 `No module named 'pytz'`（依赖元数据未带上）。
   - 修复：补装 `pytz`（2026.3.post1）。

## 安装结果（backend/.venv，2026-08-28 09:3x）
- rich 15.0.0 — Console + Progress 进度条 OK
- pandas-ta-classic 0.6.52 — sma/rsi/macd/bbands OK（`ta.version` = 0.6.52）
- empyrical-reloaded 0.5.12 — sharpe/sortino/max_drawdown/calmar/annual_return OK（导入名 `empyrical`）
- optuna 4.9.0 — create_study + optimize(12 trials) OK
- 冒烟脚本：`backend/scripts/plugin_smoke_test_20260828.py`（可复用）

## 集成注意
- 集成代码按 b19 节奏排期（不赶 8-28 20:30 启动）；守卫：优化目标口径=3日胜率≥55%/年化80% 不变、试验数受样本≥20 且 K线完整约束、优化器只探索不改回放/核验链路。
- 当前运行中的服务未 import 新库，**无需重启**。
