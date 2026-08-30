# 任务 B10（Claude 执行）：交易计划盈亏比/期望值自动测算（P0-1）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只修改/创建下列文件。

## 背景
项目 `backend/app/services/risk_service.py` 已有交易计划（TradePlan：entry_price/stop_price/target_price 等）与纯函数 `plan_verdict`。游资心法"下注前看赔率"：需要自动测算每笔计划的**盈亏比（风险回报比）与期望值**，期望为负或盈亏比过低时提示不做。

先 Read：`backend/app/services/risk_service.py`（找 plan_verdict 与 _plan_to_dict/create_plan 位置）、`backend/tests/test_risk.py`（测试风格）、`backend/app/api/routers/risk.py`。

## 要做的事

### 1) `backend/app/services/risk_service.py`（修改，新增纯函数 + 接入计划输出）
- 新增纯函数 `plan_odds(entry: float | None, stop: float | None, target: float | None, win_rate: float = 0.45) -> dict`：
  ```python
  {"risk_reward": float|None,   # 盈亏比 = (target-entry)/(entry-stop)，任一缺或<=0 → None
   "expectancy": float|None,    # 期望值 = win_rate*盈利R - (1-win_rate)*1R = win_rate*(rr) - (1-win_rate)，用 R 为单位
   "win_rate": float,           # 入参胜率假设（默认 0.45）
   "verdict": str,              # "赔率高可做"(rr>=2) / "赔率一般"(1.5<=rr<2) / "赔率不足建议不做"(rr<1.5 或 None)
  }
  ```
  边界：stop>=entry 或 target<=entry 时 rr=None 且 verdict="赔率不足建议不做"；win_rate 合法范围 0.01-0.99（越界钳制）。
- 在 `_plan_to_dict` 输出里加 `"odds": plan_odds(entry, stop, target)`（entry/stop/target 都 None 时 odds 全 None，verdict 用"未设置止损/目标价"）。
- 在 `get_plan_review` 的 verdict 里也补上 odds（保持原结构，新增键）。

### 2) `backend/tests/test_risk.py`（新增测试类 TestPlanOdds）
- entry=10 stop=8 target=14 → rr=2.0、expectancy=0.45*2-0.55=0.35、verdict="赔率高可做"
- entry=10 stop=9 target=11 → rr=1.0、expectancy=-0.1、verdict="赔率不足建议不做"
- entry=10 stop=9 target=11.5 → rr=1.5、verdict="赔率一般"
- stop>=entry（entry=10 stop=10.5 target=14）→ rr=None、verdict="赔率不足建议不做"
- 全 None → rr None、verdict="未设置止损/目标价"；win_rate=0.9 → expectancy 更高；win_rate=0 钳制为 0.01
- create_plan 后 _plan_to_dict 含 odds 键（DB 测试，monkeypatch 内存库——复用该文件现有 _patch_db fixture）

## 完成标准
回复一行总结：修改文件 + plan_odds 返回键数 + 新增测试函数数。不要运行命令。不要改 main.py / models/__init__.py。
