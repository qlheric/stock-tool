"""财经快讯采集服务：东财快讯 → 分析（板块/方向/无用过滤）→ 入库。

- 30 分钟轮询：ak.stock_info_global_em（一次约 200 条，分钟级实时）
- 无用过滤：无板块 + 中性（|score|<阈值）→ 丢弃，不落库不缓存不备份
- 存量清理：超保留期（默认 24h，快讯时效性强）删除；兜底删无用存量
"""
import datetime as dt

from app.collectors.base import retry
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.news_flash import NewsFlash
from app.services.news_analyzer import analyze_flash

logger = get_logger("news_flash", "data")

# 快讯保留小时数（超期删除，时效性强）
FLASH_RETENTION_HOURS = 24


@retry(max_tries=3)
def _fetch_flash(limit: int = 200) -> list[dict]:
    """东财全球财经快讯。"""
    import akshare as ak

    df = ak.stock_info_global_em()
    rows = []
    for _, row in df.head(limit).iterrows():
        rows.append(
            {
                "title": str(row.get("标题", "")).strip(),
                "summary": str(row.get("摘要", "")).strip(),
                "publish_time": str(row.get("发布时间", "")).strip(),
                "url": str(row.get("链接", "")).strip(),
            }
        )
    return rows


def update_news_flash(limit: int = 200) -> dict:
    """采集并分析快讯：无用丢弃、有用入库（url 去重）。"""
    try:
        records = _fetch_flash(limit)
    except Exception as exc:  # noqa: BLE001
        logger.warning("快讯拉取失败: %s", exc)
        return {"fetched": 0, "inserted": 0, "filtered": 0, "error": str(exc)}

    db = SessionLocal()
    inserted = 0
    filtered = 0
    try:
        now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for rec in records:
            title = rec["title"]
            if not title:
                continue
            result = analyze_flash(title, rec["summary"])
            # 无用新闻：直接丢弃（不落库、不缓存、不进备份）
            if result["useless"]:
                filtered += 1
                continue
            url = rec["url"] or f"flash-{rec['publish_time']}-{title[:40]}"
            exists = db.query(NewsFlash.id).filter(NewsFlash.url == url).first()
            if exists:
                continue
            db.add(
                NewsFlash(
                    title=title[:290],
                    summary=rec["summary"][:800],
                    publish_time=rec["publish_time"] or now,
                    url=url[:290],
                    sector="、".join(result["sectors"]),
                    direction=result["direction"],
                    score=result["score"],
                    important=1 if result["important"] else 0,
                    created_at=now,
                )
            )
            inserted += 1
        db.commit()
        logger.info("快讯采集：拉取 %d，入库 %d，过滤无用 %d", len(records), inserted, filtered)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("快讯入库失败: %s", exc)
        return {"fetched": len(records), "inserted": inserted, "filtered": filtered, "error": str(exc)}
    finally:
        db.close()

    removed = cleanup_news_flash()
    return {"fetched": len(records), "inserted": inserted, "filtered": filtered, "removed": removed}


def cleanup_news_flash() -> int:
    """清理：超保留期快讯 + 兜底删无用存量（无板块+中性）。"""
    db = SessionLocal()
    try:
        cutoff = (dt.datetime.now() - dt.timedelta(hours=FLASH_RETENTION_HOURS)).strftime("%Y-%m-%d %H:%M:%S")
        removed = 0
        # 1) 超期删除
        expired = db.query(NewsFlash).filter(NewsFlash.publish_time < cutoff).delete()
        removed += expired
        # 2) 兜底：无用存量（无板块 + 中性 + 低分）
        useless = (
            db.query(NewsFlash)
            .filter(NewsFlash.sector == "", NewsFlash.direction == "中性", NewsFlash.score == 0)
            .delete()
        )
        removed += useless
        db.commit()
        if removed:
            logger.info("快讯清理：超期 %d + 无用兜底 %d", expired, useless)
        return removed
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("快讯清理失败: %s", exc)
        return 0
    finally:
        db.close()
