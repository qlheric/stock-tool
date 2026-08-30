# 任务 B13（Claude 执行）：市场环境状态机（P1-1，全新服务）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只创建下列 2 个文件；不注册 main.py。

## 背景
战略评估结论：需要"当前市场处于牛/熊/震荡"的持续判定，作为仓位建议的环境乘数与决策摘要的环境输入。判定依据：上证指数 20 日线方向 + 量能（成交额）变化。

先 Read：`backend/app/models/kline.py`（KlineDaily：ts_code/trade_date/close/vol/amount）、`backend/app/services/market_service.py`（get_overview 风格，可选）。

## 文件 1：`G:\workagent1\stock-tool\backend\app\services\market_environment_service.py`
- 纯函数 `judge_environment(closes: list[float], amounts: list[float] | None = None) -> dict`：
  输入为按时间升序的指数收盘价序列（至少 25 个，不足返回 unknown）：
  ```python
  {"env": "牛"|"震荡"|"熊"|"unknown", "close": float(最新), "ma20": float,
   "ma20_slope_pct": float,   # 20日线近10日斜率%（(ma20_now-ma20_10ago)/ma20_10ago*100）
   "volume_trend": float|None,# 近5日均量/近20日均量（amounts 缺失则 None）
   "reason": str, "position_multiplier": float}
  ```
  判定规则（顺序）：
  1. 数据不足（len<25 或 closes 有 None）→ env="unknown", multiplier=0.8
  2. close > ma20 且 ma20_slope_pct > 0.5 → "牛"，multiplier=1.2
  3. close < ma20 且 ma20_slope_pct < -0.5 → "熊"，multiplier=0.5
  4. 否则 "震荡"，multiplier=1.0
  amounts 存在时 volume_trend = 近5日均量/近20日均量；reason 拼中文（如"收盘价高于20日线且20日线向上（斜率+1.2%），量能 1.15x"）。
- DB 函数 `get_market_environment(days: int = 60) -> dict`：
  上证指数 ts_code="000001.SH"（KlineDaily）近 days 条（升序）→ closes/amounts → judge_environment；返回 {"trade_date": 最新交易日, **判定结果}；无数据返回 {"env":"unknown",...} 不抛异常。

## 文件 2：`G:\workagent1\stock-tool\backend\tests\test_market_environment.py`
纯函数测试（不连库）：
- 上升趋势（构造 closes 递增，ma20 之上，斜率>0.5）→ "牛" multiplier 1.2
- 下降趋势 → "熊" multiplier 0.5
- 盘整（closes 在 ma20 附近波动，斜率|≤0.5|）→ "震荡" multiplier 1.0
- 数据不足（5 个点）→ "unknown"
- amounts 传入时 volume_trend 正确（构造近5日量高）

## 完成标准
回复一行总结：创建文件 + judge_environment 返回键数 + 测试函数数。不要运行命令。
