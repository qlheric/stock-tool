"""财经快讯 ORM 模型（30 分钟轮询，板块标注，无用不入库）。"""
from sqlalchemy import Column, Integer, String, Text, UniqueConstraint

from app.core.database import Base


class NewsFlash(Base):
    """东财全球财经快讯（实时，30 分钟轮询）。

    采集时已做分析：无板块+中性的无用快讯直接丢弃（不落库、不进备份）；
    入库条目带板块/方向/重要度标注，超保留期清理。
    """

    __tablename__ = "news_flash"
    __table_args__ = (
        UniqueConstraint("url", name="uq_news_flash_url"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(300), nullable=False)
    summary = Column(Text, default="")
    publish_time = Column(String(19), nullable=False, index=True)  # YYYY-MM-DD HH:MM:SS
    url = Column(String(300), default="")
    sector = Column(String(200), default="")  # 标注板块（JSON 数组字符串或顿号分隔）
    direction = Column(String(8), default="中性")  # 利好/利空/中性
    score = Column(Integer, default=0)  # 情绪分 -100~100
    important = Column(Integer, default=0)  # 1=重要
    created_at = Column(String(19), default="")
