# 任务 B8（Claude 执行）：交易日记 / 复盘日志（P3 #13，全新功能后端）

请 Claude 完成。**只允许 Read/Write/Edit/Glob/Grep 工具，禁止 Bash，禁止联网**。只创建下列 4 个文件；**不要**注册模型到 models/__init__.py、**不要**改 main.py（DSH 负责）。

## 背景与风格参考
- 项目：G:\workagent1\stock-tool（FastAPI + SQLite + SQLAlchemy）
- 参考：`backend/app/models/risk.py`（ORM 风格）、`backend/app/services/market_struct_service.py`（服务风格：纯函数可单测 + DB 函数用 `from app.core.database import SessionLocal`）、`backend/app/api/routers/risk.py`（路由风格：`{"code":0,"msg":"ok","data":...}`）、`backend/tests/test_alert.py`（内存库 monkeypatch 测试模式：create_engine("sqlite:///:memory:") + sessionmaker + monkeypatch database.SessionLocal 与目标服务模块的 SessionLocal + Base.metadata.create_all）

## 文件 1：`G:\workagent1\stock-tool\backend\app\models\journal.py`
ORM 表 `TradeJournal`（__tablename__="trade_journal"）：
- id (Integer PK)
- trade_date (String(10), nullable=False, index=True)  # 交易日 YYYY-MM-DD
- symbol (String(8), nullable=False, index=True)  # 6位代码
- name (String(32), default="")
- action (String(8), default="observe")  # buy / sell / observe
- price (Float)  # 成交价
- qty (Float)  # 股数
- pnl_pct (Float)  # 该笔盈亏 %（卖出/已实现时填）
- logic (Text, default="")  # 买入逻辑/操作理由
- review (Text, default="")  # 复盘结论（结果 vs 预期）
- lesson (Text, default="")  # 教训（纪律问题等）
- mood (Integer, default=3)  # 情绪评分 1-5（1=恐慌 5=贪婪，用于纪律自查）
- created_at (String(19), default="")

## 文件 2：`G:\workagent1\stock-tool\backend\app\services\journal_service.py`
- 纯函数 `journal_stats(rows: list[dict]) -> dict`：输入日记行列表（含 pnl_pct），返回：
  ```python
  {"total": int, "win_count": int, "loss_count": int, "win_rate": float(胜率%), "avg_pnl": float, "total_pnl": float(合计%),
   "best": float, "worst": float, "max_loss_streak": int(最长连续亏损笔数), "current_streak": int(最近连续亏损笔数, 负号表盈利连)}
  ```
  pnl_pct 为 None 的行不计入统计；空列表返回全 0 骨架。
- DB 函数 `list_journals(limit: int = 100, action: str = "") -> list[dict]`：trade_date 降序、id 降序，action 非空则过滤
- DB 函数 `create_journal(**fields) -> dict`：created_at 自动填 `dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")`
- DB 函数 `update_journal(journal_id: int, **fields) -> dict | None`：只更新存在的字段
- DB 函数 `delete_journal(journal_id: int) -> bool`
- DB 函数 `get_journal_stats(days: int = 90) -> dict`：近 N 天（trade_date >= 今天-N）的行 → journal_stats

## 文件 3：`G:\workagent1\stock-tool\backend\app\api\routers\journal.py`
`router = APIRouter(prefix="/journal", tags=["journal"])`：
- `GET /`（无尾斜杠，用 `@router.get("")`）：参数 limit=100, action="", days=90 → data={"items": [...], "stats": journal_stats}
- `POST /`：Body 字段 trade_date/symbol/action(默认 observe)/price/qty/pnl_pct/logic/review/lesson/mood，symbol 必填且 trade_date 必填，缺则 400
- `PUT /{journal_id}`：Body dict 任意字段更新
- `DELETE /{journal_id}`：404 若不存在

## 文件 4：`G:\workagent1\stock-tool\backend\tests\test_journal.py`
- 纯函数测试 journal_stats：5 行（+5/-3/None/+1/-2 → win_rate 50.0、avg 0.25、best 5、worst -3、max_loss_streak 1）；构造连续亏损 3 笔 → max_loss_streak 3；空列表安全
- DB 测试（内存库 monkeypatch）：create→list 1 条；update 后字段变化；delete 后 list 空；action 过滤；get_journal_stats 只统计近 N 天

## 完成标准
回复一行总结：创建文件列表 + journal_stats 返回键数 + 测试函数数。不要运行命令。
