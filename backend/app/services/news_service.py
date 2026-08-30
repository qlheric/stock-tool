"""市场快讯聚合：实时财经快讯（30 分钟轮询）利好/利空 + 板块标注（主页展示）。"""
import datetime as dt

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.news_flash import NewsFlash

logger = get_logger("news_service", "data")


def get_market_news(limit: int = 8, hours: int = 24) -> dict:
    """聚合最近 hours 小时快讯的利好/利空（带板块标注，重要优先）。

    返回 {bullish: [...], bearish: [...], ts}
    每项：{title, sector, direction, score, important, publish_time, url}
    来源：NewsFlash（东财快讯，采集时已过滤无用新闻）。
    """
    cutoff = (dt.datetime.now() - dt.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")
    db = SessionLocal()
    try:
        rows = (
            db.execute(
                select(NewsFlash)
                .where(NewsFlash.publish_time >= cutoff, NewsFlash.direction.in_(["利好", "利空"]))
                .order_by(NewsFlash.publish_time.desc())
                .limit(300)
            )
            .scalars()
            .all()
        )
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        db.close()

    bullish = []
    bearish = []
    for n in rows:
        item = {
            "title": n.title,
            "sector": n.sector,
            "direction": n.direction,
            "score": n.score,
            "important": bool(n.important),
            "publish_time": n.publish_time,
            "url": n.url,
        }
        if n.direction == "利好":
            bullish.append(item)
        else:
            bearish.append(item)

    # 排序：重要优先 → 情绪强度 → 时间
    def _key(x):
        return (x["important"], abs(x["score"] or 0), x["publish_time"] or "")

    bullish.sort(key=_key, reverse=True)
    bearish.sort(key=_key, reverse=True)

    return {
        "bullish": bullish[:limit],
        "bearish": bearish[:limit],
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
    }
