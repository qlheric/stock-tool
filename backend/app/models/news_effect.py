"""新闻/政策事件 → 市场 映射与有效性进化（消息层面把握的进化闭环）。

设计（回答"消息关键信息如何把握"）：
1. 事件题材映射：政策/时事关键词 → 受益方向（如"十五五规划"→新质生产力/AI/低空经济/高端制造）
2. 消息有效性跟踪：每条重要事件记录 → 市场环境快照 → 跟踪相关板块 3/5/10 日实际表现
3. 有效性进化：按"事件类型 × 市场环境"分组统计发酵率（板块 3 日涨幅是否兑现），
   提炼【有效事件特征】——哪些类型新闻在当前环境下真正驱动市场，作为选股参考
4. 机理内置：不只看消息本身，看"消息 × 环境 × 资金验证"共振（利好在退潮期会被无视）
"""
import datetime as dt
import json

from sqlalchemy import Column, Float, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class NewsTopicMap(Base):
    """事件题材映射知识库：关键词/事件 → 受益方向（可进化调整）。"""

    __tablename__ = "news_topic_map"
    __table_args__ = (UniqueConstraint("keyword", "topic", name="uq_topic_keyword_topic"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    keyword = Column(String(60), nullable=False, index=True)  # 触发词，如"十五五规划"
    topic = Column(String(60), nullable=False)  # 受益方向，如"新质生产力"
    event_type = Column(String(20), default="政策")  # 政策/行业/公司/宏观
    industry_hint = Column(String(60), default="")  # 关联行业板块（供行情验证）
    hit_count = Column(Integer, default=0)  # 命中次数
    valid_rate = Column(Float, default=None)  # 有效发酵率（板块 3 日正收益占比）
    avg_3d = Column(Float, default=None)  # 平均 3 日板块表现
    last_updated = Column(String(19), default="")


class NewsEffect(Base):
    """消息有效性跟踪：事件 → 市场环境 → 后续板块表现（进化数据源）。"""

    __tablename__ = "news_effect"
    __table_args__ = (UniqueConstraint("news_key", name="uq_news_effect_key"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    news_key = Column(String(80), nullable=False)  # 事件指纹（关键词+日期）
    title = Column(String(200), default="")
    keyword = Column(String(60), default="")
    topic = Column(String(60), default="")
    event_type = Column(String(20), default="")
    industry_hint = Column(String(60), default="")
    publish_date = Column(String(10), default="")
    environment = Column(String(10), default="")  # 发布时市场环境（牛/熊/震荡）
    emotion_phase = Column(String(10), default="")  # 情绪周期
    sector_3d = Column(Float, default=None)  # 相关板块 3 日涨幅（发酵验证）
    sector_5d = Column(Float, default=None)
    valid_3d = Column(Integer, default=0)  # 3 日板块正收益=1
    status = Column(String(10), default="跟踪中")  # 跟踪中/已发酵/未发酵
    created_at = Column(String(19), default="")


# ---------------- 事件题材映射知识库（初始种子，随进化调整） ----------------
# 准则：只映射"政策级别、市场能形成共识"的方向；细化到可验证的行业板块
SEED_TOPIC_MAP = [
    # 宏观规划
    ("十五五规划", "新质生产力", "政策", "人工智能"),
    ("十五五规划", "低空经济", "政策", "航空航天"),
    ("十五五规划", "高端制造", "政策", "通用设备"),
    ("十五五规划", "半导体自主", "政策", "半导体"),
    ("新质生产力", "人工智能", "政策", "人工智能"),
    ("数字经济", "数据要素", "政策", "计算机"),
    # 产业政策
    ("人工智能+", "AI应用", "政策", "人工智能"),
    ("国产替代", "半导体自主", "政策", "半导体"),
    ("低空经济", "低空经济", "政策", "航空航天"),
    ("人形机器人", "人形机器人", "产业", "通用设备"),
    ("商业航天", "商业航天", "产业", "军工电子"),
    ("量子科技", "量子科技", "政策", "通信设备"),
    # 新能源/周期
    ("碳达峰", "光伏", "政策", "光伏设备"),
    ("新型储能", "储能", "政策", "电池"),
    # 金融/消费
    ("活跃资本市场", "券商", "政策", "证券"),
    ("以旧换新", "家电", "政策", "家电行业"),
    # 事件型
    ("降准", "大金融", "宏观", "银行"),
    ("降息", "大金融", "宏观", "银行"),
]
