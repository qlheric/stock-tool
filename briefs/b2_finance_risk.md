# 任务 B2：财务暴雷预警服务（P2 排雷）

你在为 G:\workagent1\stock-tool 项目（FastAPI + SQLite 的 A 股工具）写代码。**只使用 Read/Write/Edit/Glob/Grep 工具，禁止 Bash**。只创建下列新文件，不得修改任何其他文件。

## 背景
项目有全市场财务数据表 `financial_metric`。先 Read 模型文件 `G:\workagent1\stock-tool\backend\app\models\enhance.py` 确认 FinancialMetric 类的确切列名（可能有 eps/bps/roe/revenue_yoy/profit_yoy/gross_margin/debt_ratio 等），再决定可用指标。同时 Read `G:\workagent1\stock-tool\backend\app\services\risk_service.py` 的前 140 行学习本项目纯函数+DB 函数的代码风格（纯函数无库依赖可单测，DB 函数用 `from app.core.database import SessionLocal`，测试时 monkeypatch）。

## 排雷规则（蒋静清单，业界通行）
按季度财务序列（按 report_date 升序）识别以下信号，每条信号给出证据（哪两期、数值）：
1. **营收恶化**：revenue_yoy 连续 2 期下滑且最新 < 0（若字段缺失则跳过该信号）
2. **毛利率恶化**：gross_margin 连续 2 期下滑（每期下滑 >1pct）
3. **净利恶化**：profit_yoy 连续 2 期下滑且最新 < 0
4. **ROE 恶化**：roe 连续 2 期下滑且最新 < 5（%）
5. **高负债**：最新 debt_ratio > 70（%）
6. **现金流由正转负**：若模型有经营现金流字段（如 ocf_yoy / cashflow 相关），最新一期为负且上一期为正 → 命中；字段不存在则跳过
7. **应收/存货异常**：若模型有应收/存货相关字段且存在"最新一期增速显著高于营收增速（差 >30pct）"→ 命中；不存在则跳过

## 要创建的文件

### 1) `G:\workagent1\stock-tool\backend\app\services\finance_risk_service.py`
- 纯函数 `detect_finance_risk(metrics: list[dict]) -> dict`：
  输入 metrics = 财务记录列表（按 report_date 升序，dict 的键与 FinancialMetric 列名一致，数值可能为 None）。
  输出：
  ```python
  {
    "risk_score": int,          # 0-100：每条命中信号 +20，封顶 100
    "risk_level": str,          # "低风险"(<20) / "中风险"(20-59) / "高风险"(>=60)
    "signals": [                # 命中信号列表
        {"id": "revenue_decline", "name": "营收恶化", "evidence": "2025Q1→2025Q2: -3.2%→-8.1%"},
    ],
    "checked": [str],           # 实际检查过的信号名（字段缺失的信号不在此列，如"现金流由正转负"缺字段时）
    "latest_report": str,       # 最新报告期
  }
  ```
  所有数值判断要容忍 None（None 视为无法判断，跳过该期）；连续下滑判断至少需要 2 期有效数据。
- DB 函数 `scan_finance_risk(limit: int = 30) -> dict`：
  从 financial_metric 取全市场最新数据，逐股按 symbol 聚合序列（同一 symbol 的 report_date 升序），调用 detect_finance_risk，只保留 risk_score >= 40 的股票，按分数降序，返回 `{"total_scanned": int, "risky": [...], "signal_stats": {"revenue_decline": n, ...}}`。注意股票总数约 5543、财务记录约 7 万行，查询要高效（一次性取全表在 Python 内聚合即可，不要逐股查库）。
  返回的 risky 条目：`{symbol, name?, risk_score, risk_level, signals, latest_report}`（name 字段若 financial_metric 表没有就用 symbol；有 name 列则带上）。

### 2) `G:\workagent1\stock-tool\backend\tests\test_finance_risk.py`
pytest 纯测试（不连库，只测 detect_finance_risk；scan_finance_risk 需要库，用 monkeypatch 内存 SQLite 建 financial_metric 表太重——**跳过 DB 测试，只测纯函数**，参考 tests/test_market_struct.py 的纯函数测试风格）：
- 全健康数据（营收+10%、毛利稳、ROE 15、负债 40）→ score 0、低风险、signals 空
- 营收连续下滑且为负 + 高负债 → score 40、中风险、signals 含"营收恶化"与"高负债"
- 5 条信号全命中（构造含现金流字段、应收字段的输入）→ 封顶 100、高风险
- 字段全部缺失（空 dict 列表/None 值）→ 不崩，checked 含缺失说明逻辑（signals 空、score 0）
- 只有一期数据（无法判断连续性）→ 连续类信号不命中、最新期单点信号（如高负债）仍可命中
- 输入空列表 → 安全返回

## 完成标准
写完后回复一行总结：创建的文件 + detect_finance_risk 支持的全部信号 id 列表 + 测试函数数。不要运行任何命令。
