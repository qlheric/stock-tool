# 任务 B9（Claude 执行）：个股速查卡（P3 #14，全新功能后端聚合）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只创建下列 3 个文件；**不要**注册到 main.py（DSH 负责）。

## 背景
聚合"个股一页通"：基本信息/板块/行情/财务/估值/解禁/质押/龙虎榜/题材/财务风险。数据全部来自项目现有表（无新数据源）。

## 必读模型文件（确认字段名后用）
- `backend/app/models/stock.py`（StockBasic：symbol/name/industry/market/list_date/total_share/float_share）
- `backend/app/models/board.py`（StockBoard：symbol→board 新浪行业）
- `backend/app/models/kline.py`（KlineDaily：ts_code/trade_date/close/pct_chg）
- `backend/app/models/enhance.py`（FinancialMetric：ts_code/report_date/roe/revenue_yoy/profit_yoy/gross_margin/debt_ratio；ValuationDaily：ts_code/indicator(pe_ttm,pb)/trade_date/value）
- `backend/app/models/unlock.py`（UnlockEvent：symbol/free_date/ratio/free_type）
- `backend/app/models/pledge.py`（PledgeRatio：symbol/pledge_ratio/pledge_mv）
- `backend/app/models/market_struct.py`（LhbStock：symbol/trade_date/lhb_net；ThsHot：symbol/reason）
- `backend/app/services/finance_risk_service.py`（`detect_finance_risk(metrics: list[dict]) -> dict`，返回 risk_score/risk_level/signals/latest_report；metrics 按 report_date 升序的财务 dict 列表）

## 文件 1：`G:\workagent1\stock-tool\backend\app\services\stock_card_service.py`
- 纯函数 `assemble_card(basic: dict | None, board: str | None, quote: dict | None, finance: dict | None, risk: dict | None, valuation: dict | None, unlock: list[dict], pledge: dict | None, lhb: dict | None, ths: dict | None) -> dict`：
  所有入参可能为 None/空；输出固定结构：
  ```python
  {"basic": {...} | None, "board": str | None, "quote": {...} | None,
   "finance": {...} | None, "risk": {...} | None, "valuation": {...} | None,
   "unlock": [{"free_date","ratio","risk"}...], "pledge": {...} | None,
   "lhb": {"times": int, "net": float} | None, "ths_reason": str | None}
  ```
  unlock 条目 risk 用 `unlock_risk` 逻辑（可直接 import `backend/app/services/unlock_service.py` 的 `unlock_risk`：>=5 高冲击/>=3 中冲击/>=0 低冲击）；quote 形如 {"trade_date","close","pct_chg"}；lhb 入参形如 {"times": n, "net": x}。
- DB 函数 `get_stock_card(symbol: str) -> dict`：
  1. 归一化 symbol（去前缀/非数字）
  2. StockBasic 查基本信息（按 symbol）；不存在返回 {"error": "未找到股票"}
  3. StockBoard 查行业；KlineDaily 最新 close/pct_chg（ts_code=xx.SH/SZ/BJ 需按 symbol 匹配——**注意**：用 `StockBasic.ts_code` 查 KlineDaily.ts_code）
  4. FinancialMetric 该股全部记录（report_date 升序）→ 最新一期做 finance，并调 detect_finance_risk 得 risk
  5. ValuationDaily 该 ts_code 最新 pe_ttm 与 pb
  6. UnlockEvent 未来 30 天（free_date >= 今天 且 <= 今天+30，升序，取前 5）
  7. PledgeRatio 最新一条；LhbStock 近 30 天（times=条数，net=lhb_net 合计）；ThsHot 当日该 symbol 的 reason
  8. 调用 assemble_card 返回
  全部子查询各自 try/except 容错（某块失败置 None 不整体崩）。

## 文件 2：`G:\workagent1\stock-tool\backend\app\api\routers\stock_card.py`
`router = APIRouter(prefix="/stock-card", tags=["stock-card"])`：`GET /{symbol}` → `{"code":0,"msg":"ok","data": get_stock_card(symbol)}`（data 含 error 键时直接返回 200 且 data 原样）。

## 文件 3：`G:\workagent1\stock-tool\backend\tests\test_stock_card.py`
纯函数测试 assemble_card（不连库）：
- 全 None/空 → 各键 None 且不崩
- 正常输入（basic/board/quote/finance/risk/valuation/unlock 3 条含 ratio 6.0/4.0/1.0 → 高/中/低冲击、pledge/lhb/ths）→ 各键正确映射
- unlock 空列表 → unlock 空数组
- 不需要 DB 测试（get_stock_card 联调由 DSH 做）

## 完成标准
回复一行总结：创建文件列表 + assemble_card 输出键数 + 测试函数数。不要运行命令。
