# 任务 B3：涨停四池 + 涨停揭秘 + 同花顺热点 采集落库（B2 数据源强化）

你在为 G:\workagent1\stock-tool 项目（FastAPI + SQLite 的 A 股工具）写代码。**只使用 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网测试**。只创建/修改指定的新文件。

## 先读这些文件学习模式
- `G:\workagent1\stock-tool\backend\app\collectors\market_struct_adapter.py`：适配器模式（BaseAdapter._throttle + @retry + 中文列名必须用位置索引 v=[row[c] for c in df.columns]，本项目禁用 row.get("中文列名")）
- `G:\workagent1\stock-tool\backend\app\models\market_struct.py`：ORM 风格（UniqueConstraint 幂等）
- `G:\workagent1\stock-tool\backend\app\services\ingest_market_struct.py`：入库幂等模式（_exists 检查或批量 set）
- `G:\workagent1\stock-tool\backend\app\services\fetch_market_struct_service.py`：update_* 采集函数模式
- 端点代码范本（含 URL/参数/字段，全部已在本机实测可用）：
  - `G:\workagent1\stock-tool\skills-ref\astock-skill.md` 第 2364-2518 行（东财涨停/炸板/跌停/昨涨停四池 + 同花顺涨停揭秘 + 打板情绪速算）
  - 同文件第 1092-1147 行（同花顺热点 ths_hot_reason，题材归因）
  - 同文件第 180-244 行（东财防封 em_get 限流要求：串行、间隔≥1s+抖动、会话复用、UA+Referer）

## 要创建的文件

### 1) `G:\workagent1\stock-tool\backend\app\collectors\zt_adapter.py`
类 `ZtAdapter(BaseAdapter)`（rate_limit_interval=1.2），内部用 `requests.Session()` 复用连接，常量 UA 与 Referer。所有东财请求走私有 `_em_get(url, params)`（_throttle 后发请求）。方法全部 @retry(max_tries=2)：
- `get_zt_pool(date: str) -> list[dict]`：东财涨停池。URL `https://push2ex.eastmoney.com/getTopicZTPool`，params={ut:"7eea3edcaed734bea9cbfc24409ed989", dpt:"wz.ztzt", Pageindex:0, pagesize:10000, sort:"fbt:asc", date:date}（date=YYYYMMDD）。字段映射（**price/limit_price 原始值 ÷1000**）：c→symbol(6位字符串), n→name, p/1000→price, zdp→pct, amount→amount, ltsz→float_cap, hs→turnover, lbc→limit_days, fbt→first_seal(HH:MM:SS，整数92500→"09:25:00"，用 zfill(6) 切片), lbt→last_seal, fund→seal_fund, zbc→break_times, hybk→industry, zttj.days→zt_days, zttj.ct→zt_count；返回 list，data 为 null 时返回 []。
- `get_zb_pool(date)`：炸板池。endpoint=getTopicZBPool，sort="fbt:asc"，字段：c/n/p/1000, ztp/1000→limit_price, zdp→pct, hs→turnover, fbt→first_seal, zbc→break_times, zf→amplitude, zs→speed, hybk→industry。
- `get_dt_pool(date)`：跌停池。endpoint=getTopicDTPool，sort="fund:asc"，字段：c/n/p/1000, zdp→pct, hs→turnover, fund→seal_fund, lbt→last_seal, days→dt_days, oc→open_times, hybk→industry。
- `get_yzt_pool(date)`：昨日涨停池。endpoint=getYesterdayZTPool，sort="zs:desc"，字段：c/n/p/1000, zdp→pct, hs→turnover, zf→amplitude, zs→speed, ylbc→y_limit_days, hybk→industry。
- `get_ths_limit_up(date)`：同花顺涨停揭秘。URL `https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool`，params={page:1, limit:200, field:"199112,10,9001,330323,330324,330325,9002,330329,133971,133970,1968584,3475914,9003,9004", filter:"HS,GEM2STAR", order_field:"330324", order_type:"0", date:date}。字段：code→symbol, name→name, latest→price, change_rate→pct, reason_type→reason, limit_up_type→board_type, limit_up_suc_rate→seal_rate, open_num→break_times, order_amount→seal_amount, high_days→high_days, first_limit_up_time(Unix秒)→first_time(HH:MM:SS，datetime.fromtimestamp), is_again_limit→is_again。
- `get_ths_hot(date: str | None = None)`：同花顺当日强势股（题材归因）。URL `http://zx.10jqka.com.cn/event/api/getharden/date/{date}/orderby/date/orderway/desc/charset/GBK/`（date=YYYY-MM-DD，None 用今天）。响应 json：errocode!=0 抛异常；data 列表字段：name, code→symbol, reason, close, zhangdie→change, zhangfu→pct, huanshou→turnover, chengjiaoe→amount, ddejingliang→dde_net, market。

### 2) `G:\workagent1\stock-tool\backend\app\models\zt_pool.py`
5 个 ORM 表（列都用 sqlalchemy Column，UniqueConstraint 幂等，仿 market_struct.py）：
- `ZtPool`（涨停池）：__tablename__="zt_pool"，UniqueConstraint("trade_date","symbol")；字段 id/symbol(String(8),index)/name(String(32))/trade_date(String(10),index)/price(Float)/pct(Float)/amount(Float)/float_cap(Float)/turnover(Float)/limit_days(Integer)/first_seal(String(8))/last_seal(String(8))/seal_fund(Float)/break_times(Integer)/industry(String(30))/zt_days(Integer)/zt_count(Integer)
- `ZbPool`（炸板池）：同表名 "zb_pool"，UniqueConstraint("trade_date","symbol")；id/symbol/name/trade_date/price/limit_price/pct/turnover/first_seal/break_times/amplitude/speed/industry
- `DtPool`（跌停池）：表名 "dt_pool"，UniqueConstraint("trade_date","symbol")；id/symbol/name/trade_date/price/pct/turnover/seal_fund/last_seal/dt_days/open_times/industry
- `ThsLimitUp`（同花顺涨停揭秘）：表名 "ths_limit_up"，UniqueConstraint("trade_date","symbol")；id/symbol/name/trade_date/price/pct/reason(String(120))/board_type(String(16))/seal_rate(Float)/break_times(Integer)/seal_amount(Float)/high_days(String(16))/first_time(String(8))/is_again(Integer)
- `ThsHot`（同花顺热点）：表名 "ths_hot"，UniqueConstraint("trade_date","symbol")；id/symbol/name/trade_date/reason(String(120))/close(Float)/change(Float)/pct(Float)/turnover(Float)/amount(Float)/dde_net(Float)/market(String(8))

### 3) `G:\workagent1\stock-tool\backend\app\services\ingest_zt.py`
仿 ingest_market_struct.py：`upsert_zt_pool(db, records)`、`upsert_zb_pool`、`upsert_dt_pool`、`upsert_ths_limit_up`、`upsert_ths_hot`，每个用 `_exists(db, Model, trade_date=..., symbol=...)` 跳过已存在。注意 records 里可能缺某些字段（用 rec.get(k) 构造 Model(**{k: rec.get(k)}) 只传模型存在的键）。

### 4) `G:\workagent1\stock-tool\backend\app\services\fetch_zt_service.py`
- `update_zt_pools(date: str | None = None) -> dict`：date=None 时取最近交易日（可用 `from app.services.fetch_market_struct_service` 不动——自己实现：从 `app.models.kline import KlineDaily` 查 `SELECT MAX(trade_date) FROM kline_daily` 转 YYYYMMDD）。依次采集四池+同花顺揭秘+同花顺热点并 upsert，返回各表入库行数 dict（每个数据源 try/except 单独容错，失败记 "error" 键，不让整体崩）。
- 注意：**东财四个池接口是串行调用**（adapter 内部已 throttle），同花顺两个接口间隔无所谓。

### 5) `G:\workagent1\stock-tool\backend\tests\test_zt_merge.py`
纯函数测试（不连库）——所以你需要一个纯函数文件：把"合并逻辑"放进 `G:\workagent1\stock-tool\backend\app\services\zt_service.py`：
- `merge_zt_detail(zt_rows: list[dict], ths_rows: list[dict]) -> list[dict]`：按 symbol 把同花顺揭秘的 reason/board_type/seal_rate/high_days 并入涨停池行（zt 行缺则跳过；ths 有的 symbol 才合并），返回合并后的 zt 列表。
- `calc_sentiment(zt_rows, zb_rows, dt_rows, yzt_rows) -> dict`：返回 {"zt_count", "zb_count", "dt_count", "break_rate"(炸板率%=zb/(zt+zb)*100), "max_height"(max(limit_days)), "ladder"(dict 板数→家数, 升序), "promote_rate"(晋级率：yzt 行中 pct>=9.8 的数量/yzt 总数*100，无 yzt 则 None)}
测试用例：
- merge：zt 2 行 + ths 1 行 → 只有对应 symbol 的行带 reason/board_type；无对应 ths 的行不带这些键
- calc_sentiment：构造 zt 3（limit_days 1,2,3）、zb 1、dt 2、yzt 4（其中 2 只 pct>=9.8）→ zt_count=3, break_rate=25.0, max_height=3, ladder={1:1,2:1,3:1}, promote_rate=50.0
- calc_sentiment 空输入不崩（全 0/None）

## 约束
- 中文列名/JSON 键取值只用 v=[row[c] for c in df.columns] 或 dict.get；requests 响应用 .json()。
- 不要写任何 __main__、不要执行、不要 import 未安装的第三方库（只用 requests/datetime/json + 项目内模块）。
- 文件编码 UTF-8。

## 完成标准
回复一行总结：创建的文件列表 + 各表的 UniqueConstraint 字段 + 测试函数数。不要运行命令。
