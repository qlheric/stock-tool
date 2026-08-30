# 任务 B7（Claude 执行）：P3 战法知识库（全新功能，后端部分）

请 Claude 完成以下任务。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网，禁止修改简报未列出的文件。**

## 背景
这是项目从未做过的全新功能（已确认代码库无相关实现），素材在：
- `G:\workagent1\stock-tool\skills-ref\youzi-skill.md`（23 位游资心法：市场三态→仓位区间、8 大流派心法、三大实战战法、止损铁律、每日复盘流程）
- 项目风格参考：`G:\workagent1\stock-tool\backend\app\models\risk.py`（ORM）、`G:\workagent1\stock-tool\backend\app\services\market_struct_service.py`（服务函数风格，SessionLocal + 中文 docstring）、`G:\workagent1\stock-tool\backend\api\routers\market_struct.py`（路由风格）

## 要做的事（4 个新文件）

### 1) `G:\workagent1\stock-tool\backend\app\models\knowledge.py`
ORM 表 `StrategyKnowledge`（__tablename__="strategy_knowledge"）：
- id (Integer PK)
- key (String(32), unique=True, nullable=False)  # 战法唯一标识，如 "dragon_main"
- name (String(32), nullable=False)  # 战法名，如 "龙头主升战法"
- category (String(16), nullable=False, index=True)  # 流派：龙头战法/打板/低吸/趋势/纪律/情绪
- env (Text)  # 适用环境（什么行情/什么前提）
- trigger (Text)  # 触发条件（满足哪些条件才用）
- entry (Text)  # 买入要点
- stop (Text)  # 止损规则
- exit (Text)  # 卖出规则
- risk (Text)  # 风险提示
- source (String(64))  # 素材来源，统一 "23位游资心法(youzi-trading-skill)"
- sort_order (Integer, default=0)  # 展示排序

### 2) `G:\workagent1\stock-tool\backend\app\services\knowledge_service.py`
- 模块级常量 `SEED_KNOWLEDGE: list[dict]`，内置 **8 条**战法（内容从 youzi-skill.md 提取，每条各字段写 2-3 句精炼中文，不要照抄原文，提炼要点）：
  1. key="dragon_main" 龙头主升战法（category=龙头战法）：适用=市场有明确热点题材+龙头三连板启动；触发=板块龙头+主升浪确认；买入=启动日重仓、换手确认；止损=跌破启动平台；卖出=筑顶信号/题材弱转；风险=高位接盘
  2. key="daban" 打板战法（打板）：适用=情绪回暖/高潮期；触发=题材够热+放量涨停+板块龙头；买入=板上确认（一字板不打）；止损=炸板快速处理、次日不反包即走；卖出=次日高开兑现或冲高走；风险=炸板率高的分歧日慎打
  3. key="chaodie" 超跌反弹战法（低吸）：适用=弱势市场冰点；触发=连续缩量止跌/缩量下跌后放量杀跌/放量小阳止跌（三大信号之一）；买入=确认反弹再动、轻仓；止损=跌破前低；卖出=反弹乏力即走；风险=阴跌不进场
  4. key="dixi_huicai" 低吸回踩战法（低吸）：适用=强势龙头趋势中；触发=龙头回踩关键均线/反包；买入=突破回踩低吸；止损=支撑失守；卖出=反包无力/趋势破坏；风险=接飞刀
  5. key="qushi" 趋势狙击战法（趋势）：适用=产业主线+大票趋势；触发=趋势启动+大资金布局；买入=趋势确认介入、重仓可持数月；止损=趋势坏掉减仓；卖出=趋势破位；风险=大市值波动慢
  6. key="qingxu" 情绪周期心法（情绪）：适用=每日判断市场强弱；触发=涨停家数/连板高度/昨日涨停表现三指标；买入=回暖试探/高潮积极/退潮空仓（三态仓位：强60-80%/震荡30-50%/弱0-20%）；止损=情绪退潮无条件减仓；卖出=高潮兑现；风险=情绪滞后
  7. key="zhisun" 止损铁律（纪律）：适用=所有短线交易；触发=买入后亏损；买入=不适用；止损=亏损单不过夜、不补仓摊成本、盈亏不重要对错才重要；卖出=按纪律执行；风险=侥幸心理是最大敌人
  8. key="fupan" 每日复盘流程（纪律）：适用=每日收盘后；触发=无；买入=不适用；止损=不适用；卖出=不适用；env=看大盘强弱→看板块轮动→看龙头；risk=短线最多看20只
- `seed_knowledge_if_empty() -> int`：SessionLocal 查询 StrategyKnowledge 总数，为 0 时批量插入 SEED_KNOWLEDGE，返回插入条数（幂等：已有则返回 0）
- `get_knowledge(category: str = "") -> list[dict]`：查询全部（sort_order 升序）或按 category 过滤，返回 dict 列表（含全部字段）

### 3) `G:\workagent1\stock-tool\backend\api\routers\knowledge.py`
- `router = APIRouter(prefix="/knowledge", tags=["knowledge"])`
- `GET /`：调用 `get_knowledge(category)`（category 查询参数默认为空），返回 `{"code":0,"msg":"ok","data":{"items": [...], "categories": [去重后的流派列表]}}`
- 注意：路由前缀为 /knowledge，挂载后完整路径是 /api/v1/knowledge/

### 4) `G:\workagent1\stock-tool\backend\tests\test_knowledge.py`
pytest（仿 test_risk.py 的内存库 monkeypatch 模式：创建内存 engine+session，monkeypatch database.SessionLocal 与 knowledge_service.SessionLocal，建表后测试）：
- `test_seed`：seed_knowledge_if_empty() 返回 8；再次调用返回 0（幂等）
- `test_seed_fields`：SEED_KNOWLEDGE 每条都含 key/name/category/env/entry/stop/exit/risk 且非空（循环断言）
- `test_get_all`：get_knowledge() 返回 8 条且按 sort_order 升序
- `test_filter_category`：get_knowledge(category="纪律") 只返回该流派（≥2 条）
- `test_categories`：去重后流派列表非空且含 "龙头战法"

## 完成标准
回复一行总结：创建文件列表 + SEED_KNOWLEDGE 条数 + 测试函数数。不要运行命令。**不要注册模型到 models/__init__.py、不要改 main.py——那些由 DSH 负责，你只创建上述 4 个文件。**
