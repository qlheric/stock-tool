# 任务 B16（Claude 执行）：策略失效监控按市场环境分层（P2-3）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只修改/创建下列文件。

## 背景
`backend/app/services/strategy_monitor_service.py` 已有 `monitor_strategy(rows_sorted_by_date)`（近10笔胜率<40% 失效/比整体低15pt 衰减/正常）。战略评估结论：同策略在牛市有效、震荡市可能失效——需要**按市场环境分层监控**。

先 Read：`backend/app/services/strategy_monitor_service.py`（核心逻辑）、`backend/app/services/market_environment_service.py`（若已存在，是同级同事写的环境判定；不存在则以本项目 `backend/app/services/market_service.py` 为准参考）。

## 要做的事

### 1) `G:\workagent1\stock-tool\backend\app\services\strategy_monitor_service.py`（修改，新增纯函数）
- 新增纯函数 `monitor_by_environment(rows_sorted_by_date, env_map: dict) -> dict`：
  输入 rows（按 pick_date 升序，含 pick_date/pct_1d）+ env_map（{pick_date: "牛"/"震荡"/"熊"/"unknown"}）：
  ```python
  {"total": int,
   "by_env": {"牛": {monitor_strategy 输出}, "震荡": {...}, "熊": {...}, "unknown": {...}},  # 键只含实际出现的环境
   "failed_envs": [str],       # status=="fail" 的环境列表
   "decayed_envs": [str],      # status=="decay" 的环境列表
   "note": str}                # 总结句，如"震荡市策略疑似失效（近10笔胜率32%），建议震荡市暂停该策略"
  ```
  实现：按 env_map 把 rows 分组（每组仍按日期升序），每组调 monitor_strategy；分组内记录 <10 笔时 status=insufficient 照常输出。
- 注意保持现有 monitor_strategy 不动（向后兼容），只新增。

### 2) `G:\workagent1\stock-tool\backend\tests\test_strategy_monitor.py`（新建）
纯函数测试（不连库，直接构造 rows + env_map）：
- 三环境各有数据：牛 12 笔胜率高（normal）、震荡 10 笔胜率 35%（fail）、熊 8 笔（insufficient）→ by_env 三键、failed_envs=["震荡"]
- 只有震荡一种环境 → by_env 单键
- 空 rows → total 0、by_env {}
- env_map 缺失日期的行归入 "unknown"

## 完成标准
回复一行总结：修改文件 + monitor_by_environment 返回键数 + 测试函数数。不要运行命令。不要改 main.py / 路由。
