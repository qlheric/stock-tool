# 任务 B5：股权质押风险（P2 排雷）

你在为 G:\workagent1\stock-tool 项目（FastAPI + SQLite 的 A 股工具）写代码。**只使用 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网测试**。只创建指定文件。

## 数据源（已在本机实测可用，全部 akshare，无中文列名坑——用位置索引 v=[row[c] for c in df.columns]）
1. `ak.stock_gpzy_pledge_ratio_em()` 全市场质押比例：列序 0序号 1股票代码 2股票简称 3交易日期 4所属行业 5质押比例 6质押股数 7质押市值 8质押笔数 9无限售股质押数 10限售股质押数 11近一年涨跌幅 12所属行业代码（2294 行）
2. `ak.stock_gpzy_pledge_ratio_detail_em()` 股东级质押明细：列序 0序号 1股票代码 2股票简称 3股东名称 4质押股份数量 5占所持股份比例 6占总股本比例 7质押机构 8最新价 9质押日收盘价 10预估平仓线 11质押开始日期 12质押结束日期 13状态（约 12.6 万行）
3. `ak.stock_gpzy_profile_em()` 市场整体质押概况（635 行，日度序列，列：交易日期/A股质押总比例/质押公司数量/质押笔数/质押总股数/质押总市值/沪深300指数/涨跌幅）

## 先读参考
- `G:\workagent1\stock-tool\backend\app\collectors\market_struct_adapter.py`（adapter 模式：BaseAdapter._throttle + @retry + 位置索引）
- `G:\workagent1\stock-tool\backend\app\models\risk.py`（ORM 风格）
- `G:\workagent1\stock-tool\backend\app\services\ingest_market_struct.py`（幂等入库）
- `G:\workagent1\stock-tool\backend\app\services\finance_risk_service.py`（同为 P2 排雷服务的风格，刚由同事写好）

## 要创建的文件

### 1) `G:\workagent1\stock-tool\backend\app\collectors\pledge_adapter.py`
类 `PledgeAdapter(BaseAdapter)`（rate_limit_interval=1.0），方法 @retry(max_tries=2)：
- `get_pledge_ratios() -> list[dict]`：接口1 → [{"symbol"(6位字符串),"name","trade_date","industry","pledge_ratio"(Float),"pledge_shares"(万股),"pledge_mv"(万元),"pledge_count"(Int),"pledge_shares_unlimit","pledge_shares_limit","pct_1y"}]
- `get_pledge_details() -> list[dict]`：接口2 → [{"symbol","name","holder","pledge_shares","holder_ratio","total_ratio","institution","latest_price","pledge_close","est_close_line"(预估平仓线),"start_date","end_date","status"}]
- `get_pledge_profile() -> list[dict]`：接口3 → [{"trade_date","total_ratio","company_count","deal_count","total_shares","total_mv","idx300","idx_pct"}]
数值统一 `_f(v)` 安全转 float（None/'-'→None，参考 market_struct_adapter 里的 _f）。

### 2) `G:\workagent1\stock-tool\backend\app\models\pledge.py`
- `PledgeRatio` 表：__tablename__="pledge_ratio"，UniqueConstraint("symbol","trade_date")；id/symbol(String(8),index)/name(String(32))/trade_date(String(10),index)/industry(String(30))/pledge_ratio(Float)/pledge_shares(Float)/pledge_mv(Float)/pledge_count(Integer)/pledge_shares_unlimit(Float)/pledge_shares_limit(Float)/pct_1y(Float)
- `PledgeDetail` 表：__tablename__="pledge_detail"，UniqueConstraint("symbol","holder","start_date")；id/symbol(String(8),index)/name(String(32))/holder(String(64))/pledge_shares(Float)/holder_ratio(Float)/total_ratio(Float)/institution(String(64))/latest_price(Float)/pledge_close(Float)/est_close_line(Float)/start_date(String(10))/end_date(String(10))/status(String(16))
- `PledgeProfile` 表：__tablename__="pledge_profile"，UniqueConstraint("trade_date")；id/trade_date(String(10),index)/total_ratio(Float)/company_count(Integer)/deal_count(Integer)/total_shares(Float)/total_mv(Float)/idx300(Float)/idx_pct(Float)

### 3) `G:\workagent1\stock-tool\backend\app\services\ingest_pledge.py`
`upsert_pledge_ratios(db, records)`、`upsert_pledge_details(db, records)`、`upsert_pledge_profile(db, records)`：_exists 跳过已有（键分别用 (symbol,trade_date) / (symbol,holder,start_date) / trade_date）。

### 4) `G:\workagent1\stock-tool\backend\app\services\fetch_pledge_service.py`
`update_pledge_data() -> dict`：三接口分别采集+upsert，各自 try/except 容错（失败记 "error"），返回 {"ratios": n, "details": n, "profile": n}。

### 5) `G:\workagent1\stock-tool\backend\app\services\pledge_service.py`
- 纯函数 `pledge_risk(ratio: float | None) -> str`：None→"未知"；>=50→"极高风险"；>=30→"高风险"；>=20→"中风险"；>=10→"低风险"；否则"安全"
- 纯函数 `pledge_warnings(rows: list[dict]) -> dict`：输入 pledge_ratio 行列表（含 pledge_ratio 字段），返回 {"total", "high_count"(>=30%), "mid_count"(20-30%), "top": 按 pledge_ratio 降序前 30 条（每条加 risk 字段）}
- DB 函数 `get_pledge_warnings() -> dict`：SessionLocal 查 pledge_ratio 全部→pledge_warnings 纯函数
- DB 函数 `get_stock_pledge(symbol: str) -> dict`：单股 {"ratio": 最新一条 pledge_ratio 行, "details": 该股 pledge_detail 全部（end_date 降序）, "profile": pledge_profile 最近 10 条（trade_date 升序）}
- DB 函数 `get_pledge_profile() -> dict`：市场概况 {"series": 最近 60 条升序, "latest": 最新一条}

### 6) `G:\workagent1\stock-tool\backend\tests\test_pledge.py`
pytest 纯测试（仅 pledge_risk 与 pledge_warnings）：
- pledge_risk 六档边界（None/50/30/20/10/5）
- pledge_warnings：构造 5 行不同比例 → high/mid 计数正确、top 降序带 risk、空输入安全

## 约束
UTF-8；只用 akshare（接口1/2/3）+ 项目内模块；不执行、不 import 其他未安装库。

## 完成标准
回复一行总结：创建文件列表 + pledge_risk 六档字符串 + 测试函数数。不要运行命令。
