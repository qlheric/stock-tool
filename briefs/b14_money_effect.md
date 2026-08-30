# 任务 B14（Claude 执行）：赚钱效应 3-5 日趋势（P1-4）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只创建下列 2 个文件；不注册 main.py。

## 背景
情绪引擎（`backend/app/services/emotion_service.py`）已把每日情绪指标落库到 `EmotionDaily`（字段：trade_date/emotion_score/emotion_phase/prev_limit_up_avg_pct/limit_up_count/max_height 等，见 `backend/app/models/emotion.py`）。"赚钱效应"是游资判断的核心，但单日波动大，需要 **3-5 日趋势**（升温/降温）。

先 Read：`backend/app/models/emotion.py`、`backend/app/services/emotion_service.py`。

## 文件 1：`G:\workagent1\stock-tool\backend\app\services\money_effect_service.py`
- 纯函数 `money_effect_trend(rows: list[dict]) -> dict`：
  输入 rows = EmotionDaily 序列（trade_date 升序，每条含 prev_limit_up_avg_pct（昨日涨停今日均涨%）、可选 limit_up_count/max_height/emotion_score）：
  ```python
  {"trend_3d": float|None,   # 最近3日 prev_limit_up_avg_pct 均值
   "trend_5d": float|None,   # 最近5日均值
   "improving": bool|None,   # 最近3日均值 > 再前3日均值 → True；数据不足 None
   "label": "赚钱效应升温"|"赚钱效应降温"|"赚钱效应持平"|"数据不足",
   "recent": [{"trade_date","prev_limit_up_avg_pct"}...],  # 最近5日
  }
  ```
  规则：improving=True 且 trend_3d>0 → "升温"；improving=False 且 trend_3d<0 → "降温"；否则 "持平"；有效数据 <2 日 → label="数据不足"。
- DB 函数 `get_money_effect_trend(days: int = 10) -> dict`：查 EmotionDaily 近 days 天（trade_date 升序）→ 组装 rows → money_effect_trend；查不到返回全部 None/数据不足。

## 文件 2：`G:\workagent1\stock-tool\backend\tests\test_money_effect.py`
纯函数测试（不连库）：
- 升温（最近3日 [2,3,2.5] > 前3日 [0.5,0.2,-0.1]）→ improving True、"赚钱效应升温"
- 降温（最近3日 [0.5,0,-1] < 前3日 [2,1.5,2]）→ improving False、"赚钱效应降温"
- 持平（两侧相近）→ "赚钱效应持平"
- 空/单日 → "数据不足"、trend 为 None

## 完成标准
回复一行总结：创建文件 + money_effect_trend 返回键数 + 测试函数数。不要运行命令。
