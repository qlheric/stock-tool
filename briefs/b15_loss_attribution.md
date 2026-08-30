# 任务 B15（Claude 执行）：亏损归因聚合（P2-1）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只修改/创建下列文件。

## 背景
交易日记（`backend/app/services/journal_service.py`，表 TradeJournal：trade_date/symbol/action(buy,sell,observe)/pnl_pct/logic/review/lesson/mood(1-5)/created_at）已有数据。战略评估结论：需要"我的亏损主要来自哪种错误"的归因聚合——按操作类型、情绪、亏损幅度分布统计。

先 Read：`backend/app/services/journal_service.py`、`backend/tests/test_journal.py`。

## 要做的事

### 1) `G:\workagent1\stock-tool\backend\app\services\journal_service.py`（修改，新增纯函数 + DB 函数）
- 纯函数 `loss_attribution(rows: list[dict]) -> dict`：输入日记行列表（含 pnl_pct/action/mood），只统计**亏损记录（pnl_pct<0）**与整体：
  ```python
  {"total": int, "loss_count": int, "loss_pct": float,  # 亏损笔数占比%
   "total_loss": float,                                  # 亏损合计%（负值）
   "avg_loss": float,                                    # 平均亏损%
   "by_action": {"buy": {"count","avg"}, "sell": {...}, "observe": {...}},  # 按操作分组（键只含实际出现的）
   "by_mood": {1: {"count","avg"}, ..., 5: {...}},        # 亏损时情绪分布（键为出现过的 mood）
   "loss_size": {"small": n, "mid": n, "big": n},         # 小亏(>-3%)/中亏(-3~-7%)/大亏(<-7%)
   "top_lessons": [str],                                  # 出现最多的 lesson 文本（去重后按次数前3，lesson 为空不统计）
  }
  ```
  空输入返回全 0 骨架；pnl_pct 为 None 的行不计入盈亏统计（但计入 total）。
- DB 函数 `get_loss_attribution(days: int = 180) -> dict`：近 N 天（trade_date>=今天-N）行 → loss_attribution。

### 2) `G:\workagent1\stock-tool\backend\tests\test_journal.py`（新增测试类 TestLossAttribution）
纯函数测试：
- 构造含亏损/盈利/None 行 → loss_count/pct/total_loss/avg_loss 正确
- by_action 分组正确（buy 亏 2 笔 avg 正确；sell 1 笔）
- by_mood 分布正确（亏损发生在 mood=4 占多数 → 提示"贪婪时易亏"可由前端判断，后端只出数据）
- loss_size 三档计数正确（-2/-5/-8 → small/mid/big 各1）
- top_lessons 前 3（lesson 重复计数）
- 空输入安全

## 完成标准
回复一行总结：修改文件 + loss_attribution 返回键数 + 新增测试函数数。不要运行命令。不要改 main.py / models/__init__.py / 路由。
