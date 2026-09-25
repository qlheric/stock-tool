"""影子选股记录模型（三件套接入的影子模式）—— 2026-09-11 立。

用途：三入口（screener/morning/tail）在「先影子、后切换」阶段，把方向过滤前（旧）
与过滤后（新）两组评分并列落库，供 shadow_report.py 累积 ≥10 交易日对比后决定是否切换。

字段：
  date       选股日（YYYY-MM-DD）
  strategy   入口标识（morning / tail / screener_<id> / industry）
  ts_code    股票代码
  symbol     6 位代码（报告展示/回填 join 用）
  name       股票名
  score_old  过滤前分数（refine_score / composite_score，按入口）
  score_new  过滤后分数（方向软加权 score_adj；被剔除者记为 None）
  dir_pct    方向横截面分位（0=最低量能，1=最高量能；数据不足为 None）
  regime     环境四态（冰点/退潮/复苏/高潮；样本不足为 None）
  action     kept=保留 / excluded=被方向过滤剔除

⚠️ 本表为**新增影子表**，走 create_all 自动建表（不影响既有表）。
"""
from sqlalchemy import Column, Float, Integer, String, UniqueConstraint

from app.core.database import Base


class ShadowPick(Base):
    """三件套影子模式选股记录（旧/新两组并列）。"""

    __tablename__ = "shadow_pick"
    __table_args__ = (
        UniqueConstraint("date", "strategy", "ts_code", name="uq_shadow_date_strategy_code"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(String(10), nullable=False, index=True)      # 选股日
    strategy = Column(String(40), nullable=False, index=True)  # 入口标识
    ts_code = Column(String(16), nullable=False, index=True)
    symbol = Column(String(10), default="")
    name = Column(String(30), default="")
    score_old = Column(Float)   # 过滤前分数
    score_new = Column(Float)   # 过滤后分数（被剔除为 None）
    dir_pct = Column(Float)     # 方向横截面分位
    regime = Column(String(8))  # 环境四态
    action = Column(String(10), default="kept")  # kept / excluded
