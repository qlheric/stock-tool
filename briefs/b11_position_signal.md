# 任务 B11（Claude 执行）：持仓卖出信号（P0-3）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只创建下列文件；不注册模型、不改 main.py、不改 jobs.py。

## 背景
项目模拟盘 `SimPosition`（open 持仓，buy_price/stop_price）+ K 线（KlineDaily：ts_code/trade_date/close/pct_chg）+ 情绪（EmotionDaily：trade_date/emotion_phase）。目前只有"跌破止损价自动平仓"（check_stop_loss）。需要给持仓生成**卖出信号**：趋势破坏、移动止损（从持仓最高价回撤）、情绪退潮、临近止盈。

先 Read：`backend/app/models/sim.py`、`backend/app/models/kline.py`、`backend/app/models/emotion.py`、`backend/app/models/alert.py`（AlertRecord 写站内预警）、`backend/app/services/emotion_service.py`、`backend/app/services/sim_service.py`（open 持仓查询模式）。

## 要创建的文件

### 1) `G:\workagent1\stock-tool\backend\app\services\position_signal_service.py`
- 纯函数 `calc_position_signals(rows: list[dict], emotion_phase: str = "") -> list[dict]`：
  输入 rows = 每只持仓的行情 dict（字段：symbol/name/buy_price/stop_price/close（最新收盘）/ma20（最新20日均线）/high_since_buy（买入后最高收盘价）），返回信号列表，每只持仓可命中多条：
  ```python
  {"symbol","name","signal_type","label","detail","level"}  # level: warn(黄)/danger(红)/info(蓝)
  ```
  规则（信号去重，优先级 danger>warn>info，同类型取最高级）：
  1. `trend_break` 趋势破坏（danger）：close < ma20（ma20 存在时）
  2. `trailing_stop` 移动止损（danger）：high_since_buy>0 且 (close - high_since_buy)/high_since_buy*100 <= -10（从持仓最高价回撤≥10%）
  3. `stop_hit` 跌破止损价（danger）：close <= stop_price
  4. `emotion_ebb` 情绪退潮（warn）：emotion_phase in ("退潮","冰点") 且 close < buy_price（浮亏）
  5. `near_target` 临近止盈（info）：无 target 字段则跳过；有则 (target-close)/close*100 <= 3
  rows 里缺字段的不触发对应规则；空 rows 返回 []。
- DB 函数 `get_position_sell_signals() -> dict`：
  1. 查 SimPosition status='open'
  2. 每只取 KlineDaily 最近 40 条（升序）：latest close、MA20（近20条收盘均值）、high_since_buy（该股近 40 条最高收盘，若买入后才有则简单用全部近40条最高）
  3. EmotionDaily 最新一条的 emotion_phase
  4. 组装 rows → calc_position_signals
  5. 返回 {"signals": [...], "checked": n, "emotion_phase": phase}
  全部 try/except 容错。
- 可选 DB 函数 `push_position_signals(force: bool = False) -> dict`：调 get_position_sell_signals，把 danger 信号写入 AlertRecord（ts_code=symbol, content="[卖出信号]...", triggered_at=now），当日同 symbol 已写过则跳过（查 AlertRecord ts_code+symbol 当日是否已有 [卖出信号] 前缀），返回 {"pushed": n, "signals": [...]}。

### 2) `G:\workagent1\stock-tool\backend\tests\test_position_signal.py`
纯函数测试 calc_position_signals（不连库）：
- 正常 5 规则各命中一次（构造 5 只不同情况的持仓）
- 一只有多条件 → 多条信号且去重
- 空 rows → []
- 缺 ma20/high_since_buy 的持仓不触发对应规则

## 完成标准
回复一行总结：创建文件列表 + 信号类型数（signal_type 去重后）+ 测试函数数。不要运行命令。
