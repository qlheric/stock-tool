# 任务 B4：限售解禁提醒（P2 排雷）

你在为 G:\workagent1\stock-tool 项目（FastAPI + SQLite 的 A 股工具）写代码。**只使用 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网测试**。只创建/修改指定文件。

## 端点规范（东财数据中心，已实测可用的通用接口）
东财 datacenter-web 接口（龙虎榜/解禁/融资融券共用）：`https://datacenter-web.eastmoney.com/api/data/v1/get`，GET 参数：
`reportName=RPT_LIFT_STAGE, columns=ALL, filter=<过滤表达式>, pageNumber=1, pageSize=500, sortColumns=FREE_DATE, sortTypes=1, source=WEB, client=WEB`
- 解禁数据 filter 语法：`(FREE_DATE>='2026-08-15')(FREE_DATE<='2026-09-14')`（全市场区间查询）
- 返回 JSON：`result.data` 为记录列表；每行 dict 字段：`SECURITY_CODE`(6位代码)、`SECURITY_NAME_ABBR`(名称)、`FREE_DATE`(解禁日 "YYYY-MM-DD HH:MM:SS"，取[:10])、`FREE_SHARES_TYPE`(解禁类型，2026 东财已改名，旧名 LIMITED_STOCK_TYPE 废弃)、`FREE_SHARES`(解禁股数，万股)、`ABLE_FREE_SHARES`(实际可流通，万股)、`FREE_RATIO`(占总股本比，小数，×100=百分比)
- 若一页返回不足 pageSize 条则无下一页；否则 pageNumber+1 续拉（翻页上限 20 页，防异常死循环）
- **东财防封**：模块级 `requests.Session()` 复用 + 每次请求间隔 ≥1.2s（模块级时间戳节流）+ UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36"；403 不重试直接返回已拿到的数据。

## 先读参考
- `G:\workagent1\stock-tool\backend\app\collectors\market_struct_adapter.py`（adapter 风格）
- `G:\workagent1\stock-tool\backend\app\models\risk.py`（ORM 风格）
- `G:\workagent1\stock-tool\backend\app\services\ingest_market_struct.py`（入库幂等风格）

## 要创建的文件

### 1) `G:\workagent1\stock-tool\backend\app\collectors\unlock_adapter.py`
类 `UnlockAdapter`（不继承 BaseAdapter，自管理 session 与节流，因为东财要求串行+会话复用）：
- `__init__`：创建 `self.session = requests.Session()`，设置 UA；`self._last = 0.0`
- `_throttle()`：距上次 <1.2s 则 sleep 补足
- `get_unlock_calendar(start_date: str, end_date: str) -> list[dict]`：翻页拉全区间解禁，每条转成 `{"symbol","name","free_date","free_type","shares","able_shares","ratio"}`（ratio 已是百分比小数→乘 100 存百分比数值；shares/able_shares 单位万股直接存数字）；任何页失败返回已收集部分（记录 warning 日志用 `app.core.logging.get_logger("unlock_adapter","data")`）

### 2) `G:\workagent1\stock-tool\backend\app\models\unlock.py`
`UnlockEvent` 表：__tablename__="unlock_event"，UniqueConstraint("symbol","free_date","free_type")；字段 id/symbol(String(8),index)/name(String(32))/free_date(String(10),index)/free_type(String(60))/shares(Float)/able_shares(Float)/ratio(Float)/created_at(String(19), default="")

### 3) `G:\workagent1\stock-tool\backend\app\services\unlock_service.py`
- 纯函数 `unlock_risk(ratio: float | None) -> str`：ratio=None→"未知"；>=5→"高冲击"；>=3→"中冲击"；>0→"低冲击"；否则"无影响"
- 纯函数 `unlock_warnings(rows: list[dict], days: int = 30) -> dict`：输入解禁行（含 ratio/free_date/name/symbol），过滤出未来 days 天内的行（free_date >= 今天 且 <= 今天+days），按 ratio 降序；返回 `{"total", "high_count"(>=5%), "mid_count"(3-5%), "top": [每行加 risk 字段的前30条]}`
- DB 函数 `get_unlock_warnings(days: int = 30) -> dict`：SessionLocal 查 unlock_event 表（free_date 区间），调 unlock_warnings 纯函数返回
- DB 函数 `get_stock_unlocks(symbol: str) -> list[dict]`：单股解禁历史（全部，free_date 降序）

### 4) `G:\workagent1\stock-tool\backend\app\services\ingest_unlock.py`
`upsert_unlocks(db, records) -> int`：_exists(symbol, free_date, free_type) 跳过已有。

### 5) `G:\workagent1\stock-tool\backend\app\services\fetch_unlock_service.py`
`update_unlocks(days: int = 60) -> int`：start=today、end=today+days，adapter 拉取→upsert，返回入库行数；异常记录日志返回 0。

### 6) `G:\workagent1\stock-tool\backend\tests\test_unlock.py`
pytest 纯测试（不连库，仅 unlock_risk 与 unlock_warnings）：
- unlock_risk 五档（None/6.0/4.0/1.5/0）
- unlock_warnings：构造含未来10天/未来40天/过去 的行 → 只统计未来 days 天内；high/mid 计数正确；top 按 ratio 降序且带 risk 字段；空输入安全
（用 `import datetime as dt` 动态生成日期，避免硬编码今天）

## 约束
- 全部文件 UTF-8；datacenter 返回是 JSON dict（无中文列名问题，dict.get 即可）
- 不执行代码、不 import 未安装库（只用 requests/datetime/json + 项目内模块）

## 完成标准
回复一行总结：创建文件列表 + unlock_risk 五档字符串 + 测试函数数。不要运行命令。
