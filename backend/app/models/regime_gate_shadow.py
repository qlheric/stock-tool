"""环境闸门影子记录模型 —— 2026-09-11 立。

用途：环境闸门**先影子、后拦截**阶段的证据表。三入口（screener/morning/tail）每次生成
候选时，把「当时的反前视环境态 × 当前闸门档案」的判定连同候选一并落库，用于回答：

    「如果闸门生效，这几天会少做多少单、少亏/少赚多少？」

字段：
  date       选股日（YYYY-MM-DD）
  strategy   入口标识（morning / tail / screener_<id>）
  ts_code    股票代码
  symbol     6 位代码
  name       股票名
  score      该入口的候选分数（score_key 对应的原值）
  dir_pct    方向横截面分位（0=最低量能，1=最高量能；数据不足为 None）
  regime     环境四态（冰点/退潮/复苏/高潮；样本不足为 None）
  profile    生效的闸门档案名（lowturn / momentum）——**记当时值**，档案事后换也不影响审计
  direction  该档案绑定的策略方向
  blocked    1=本该被拦（落在该档案停手态）/ 0=放行
  reason     人类可读的判定理由（含停手态列表）

设计取舍：
  - **记录全部候选并打 blocked 标记**（而非只记被拦的）：让"本该拦多少单 / 共多少单"
    在同一张表内自洽，报告不必跨表 join。
  - **新建表而非给 shadow_pick 加列**：create_all 不会 ALTER 已存在的表，加列需要迁移脚本，
    而 `ensure_schema_columns.py` 属 DSH 占用文件（本单明确不碰）→ 加列会静默不生效。
  - 🔴 本表只写 `stock_tool_test.db` / 生产库的影子区，**不影响任何选股结果**。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class RegimeGateShadow(Base):
    """环境闸门影子判定记录（每次选股一行/票）。"""

    __tablename__ = "regime_gate_shadow"
    __table_args__ = (
        UniqueConstraint("date", "strategy", "ts_code", name="uq_gate_shadow_date_strategy_code"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(String(10), nullable=False, index=True)
    strategy = Column(String(40), nullable=False, index=True)
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), default="")
    name = Column(String(30), default="")
    score = Column(Float)
    dir_pct = Column(Float)
    regime = Column(String(8), index=True)
    profile = Column(String(20))
    direction = Column(String(20))
    blocked = Column(Integer, default=0, index=True)   # 1=本该被拦 / 0=放行
    reason = Column(String(200))
