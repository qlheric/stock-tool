"""消息有效性进化服务：新闻/政策事件 → 市场影响 的把握与进化。

把握准则（回答"消息关键信息如何把握、利好为何不发酵"）：
- 消息有效性 = 事件类型 × 市场环境 × 资金验证（板块实际涨幅）三者共振
- 只把"政策级、市场能形成共识"的题材纳入映射；事件后跟踪相关板块 3/5 日实际表现
- 进化目标：提炼【有效事件特征】——同类型事件在当前环境下发酵概率，
  供选股判断"这个利好该不该追、追哪个方向"
"""
import datetime as dt
import json

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.news_effect import SEED_TOPIC_MAP, NewsEffect, NewsTopicMap
from app.models.news_flash import NewsFlash

logger = get_logger("news_effect", "calc")


def _ensure_table() -> None:
    try:
        from app.core.database import Base, engine

        from app.models.news_effect import NewsEffect, NewsTopicMap  # noqa: F401

        Base.metadata.create_all(bind=engine)
    except Exception as exc:  # noqa: BLE001
        logger.warning("news_effect 建表失败: %s", exc)


def _env_snapshot() -> tuple[str, str]:
    """发布时市场环境与情绪周期快照。"""
    env = "震荡"
    phase = ""
    try:
        from app.services.market_environment_service import get_market_environment

        env = get_market_environment().get("env", "震荡")
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.core.database import SessionLocal
        from app.models.emotion import EmotionDaily

        db = SessionLocal()
        try:
            row = db.execute(
                select(EmotionDaily).order_by(EmotionDaily.trade_date.desc()).limit(1)
            ).scalar_one_or_none()
            phase = row.emotion_phase or "" if row else ""
        finally:
            db.close()
    except Exception:  # noqa: BLE001
        pass
    return env, phase


def collect_news_effects(limit: int = 200) -> int:
    """从快讯采集重要/利好事件 → 记录 NewsEffect（幂等）。

    把握方式：快讯自带板块标注（sector）与方向（direction）——直接用"板块×方向"作为
    题材映射（比关键词更贴近市场语言）；宏观政策关键词库（SEED_TOPIC_MAP）保留给
    规划类新闻（如"十五五规划"），可人工补录或接入政策新闻源。
    """
    _ensure_table()
    db = SessionLocal()
    try:
        rows = db.execute(
            select(NewsFlash).order_by(NewsFlash.publish_time.desc()).limit(limit)
        ).scalars().all()

        env, phase = _env_snapshot()
        added = 0
        for n in rows:
            title = n.title or ""
            # 只采集"重要"或"利好"事件（中性/利空不入跟踪池；利空走个股排雷）
            if not (n.important or n.direction == "利好"):
                continue
            sector = (n.sector or "").strip()
            if not sector:
                continue
            # 取第一个板块作为验证对象（板块标注以顿号/逗号分隔）
            first_industry = sector.replace("，", "、").split("、")[0].replace(",", "").strip()
            if not first_industry:
                continue
            date_s = (n.publish_time or "")[:10]
            news_key = f"{date_s}:{title[:40]}"
            exists = db.execute(
                select(NewsEffect).where(NewsEffect.news_key == news_key)
            ).scalar_one_or_none()
            if exists:
                continue
            db.add(
                NewsEffect(
                    news_key=news_key, title=title[:180],
                    keyword=title[:24], topic=first_industry, event_type="快讯",
                    industry_hint=first_industry,
                    publish_date=date_s, environment=env, emotion_phase=phase,
                    status="跟踪中", created_at=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                )
            )
            added += 1
        db.commit()
        if added:
            logger.info("消息有效性：新增事件跟踪 %d 条", added)
        return added
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("消息采集失败: %s", exc)
        return 0
    finally:
        db.close()


def backfill_sector_performance(days: int = 20) -> int:
    """回填 NewsEffect 相关板块 3/5 日表现（行业个股平均涨幅，资金验证）。

    板块表现 = StockBoard 行业中全部个股在事件日后 3/5 个交易日的平均涨跌幅。
    """
    _ensure_table()
    db = SessionLocal()
    try:
        pending = db.execute(
            select(NewsEffect).where(NewsEffect.sector_3d.is_(None))
            .order_by(NewsEffect.publish_date.asc())
            .limit(200)
        ).scalars().all()
        updated = 0
        for ev in pending:
            if not ev.publish_date or not ev.industry_hint:
                continue
            r = _industry_perf(db, ev.industry_hint, ev.publish_date)
            if r is None:
                continue
            s3, s5 = r
            ev.sector_3d = s3
            ev.sector_5d = s5
            ev.valid_3d = 1 if s3 is not None and s3 > 0 else 0
            ev.status = "已发酵" if ev.valid_3d else "未发酵"
            updated += 1
        db.commit()
        if updated:
            logger.info("消息有效性：回填板块表现 %d 条", updated)
        return updated
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("板块表现回填失败: %s", exc)
        return 0
    finally:
        db.close()


def _industry_perf(db, industry: str, base_date: str):
    """行业在 base_date 后第 3/5 个交易日的平均涨幅（%）。无数据返回 None。

    匹配策略：快讯板块名（题材/行业）与新浪行业表（StockBoard）做包含匹配；
    题材名（如 AI算力）暂时无法匹配新浪行业，需东财概念板块行情接入（后续增强）。
    """
    try:
        from sqlalchemy import or_

        from app.models.board import StockBoard
        from app.models.kline import KlineDaily

        # 包含匹配：行业名包含快讯板块名，或反之（"医药"→"医药"；"钢铁化工"→含"钢铁/化工"的行业）
        kw = industry.strip()
        if not kw:
            return None
        boards = db.execute(
            select(StockBoard.board).distinct()
            .where(or_(StockBoard.board.like(f"%{kw}%"), StockBoard.board.contains(kw[:2])))
            .limit(5)
        ).scalars().all()
        if not boards:
            return None
        # 取第一个匹配行业
        target = boards[0]
        codes = db.execute(
            select(StockBoard.symbol).where(StockBoard.board == target).limit(80)
        ).scalars().all()
        if not codes:
            return None
        ts_codes = [f"{c}.SH" if c.startswith("6") else f"{c}.SZ" for c in codes]
        # base_date 后第 3/5 个交易日（取其后 10 个交易日找第 3/5 个）
        fwd = db.execute(
            select(KlineDaily.trade_date).distinct()
            .where(KlineDaily.trade_date > base_date)
            .order_by(KlineDaily.trade_date.asc()).limit(10)
        ).scalars().all()
        if len(fwd) < 3:
            return None
        d3, d5 = fwd[2], fwd[4] if len(fwd) >= 5 else None
        base_rows = db.execute(
            select(KlineDaily).where(KlineDaily.trade_date == base_date,
                                     KlineDaily.ts_code.in_(ts_codes))
        ).scalars().all()
        if not base_rows:
            return None
        base_map = {k.ts_code: k.close for k in base_rows if k.close}
        fwd_rows = db.execute(
            select(KlineDaily).where(KlineDaily.trade_date == d3,
                                     KlineDaily.ts_code.in_(ts_codes))
        ).scalars().all()
        fwd3_map = {k.ts_code: k.close for k in fwd_rows if k.close}
        rets3 = [round((fwd3_map[t] / base_map[t] - 1) * 100, 2)
                 for t in base_map if t in fwd3_map and base_map[t]]
        if not rets3:
            return None
        avg3 = round(sum(rets3) / len(rets3), 2)
        avg5 = None
        if d5:
            fwd5_rows = db.execute(
                select(KlineDaily).where(KlineDaily.trade_date == d5,
                                         KlineDaily.ts_code.in_(ts_codes))
            ).scalars().all()
            fwd5_map = {k.ts_code: k.close for k in fwd5_rows if k.close}
            rets5 = [round((fwd5_map[t] / base_map[t] - 1) * 100, 2)
                     for t in base_map if t in fwd5_map and base_map[t]]
            if rets5:
                avg5 = round(sum(rets5) / len(rets5), 2)
        return avg3, avg5
    except Exception:  # noqa: BLE001
        return None


def evolve_topic_validity() -> dict:
    """进化：按 事件类型 × 环境 统计发酵率 → 更新题材映射的有效性（valid_rate）。"""
    _ensure_table()
    db = SessionLocal()
    try:
        rows = db.execute(
            select(NewsEffect).where(NewsEffect.sector_3d.isnot(None))
        ).scalars().all()
        # 按 关键词×事件类型 聚合
        groups: dict[tuple, list] = {}
        for r in rows:
            key = (r.keyword, r.event_type, r.environment)
            groups.setdefault(key, []).append(r)

        result = {}
        for (keyword, etype, env), items in groups.items():
            n = len(items)
            valid = sum(1 for x in items if x.valid_3d)
            avg3 = round(sum((x.sector_3d or 0) for x in items) / n, 2)
            rate = round(valid / n * 100, 1)
            # 更新题材映射有效性（宁缺毋滥：样本 < 3 不写入）
            if n >= 3:
                for topic_row in db.execute(
                    select(NewsTopicMap).where(NewsTopicMap.keyword == keyword)
                ).scalars().all():
                    topic_row.hit_count = n
                    topic_row.valid_rate = rate
                    topic_row.avg_3d = avg3
                    topic_row.last_updated = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            result[f"{keyword}|{etype}|{env}"] = {
                "n": n, "valid_rate": rate, "avg_3d": avg3,
            }
        db.commit()
        return {"groups": len(result), "detail": result}
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("题材有效性进化失败: %s", exc)
        return {"error": str(exc)}
    finally:
        db.close()


def run_news_effect_cycle() -> dict:
    """消息有效性完整闭环：采集 → 回填 → 进化（每日收盘后调用）。"""
    a = collect_news_effects()
    b = backfill_sector_performance()
    c = evolve_topic_validity()
    return {"collected": a, "backfilled": b, "evolved": c}


def seed_topic_map() -> int:
    """初始化题材映射知识库（SEED_TOPIC_MAP 幂等入库）。"""
    _ensure_table()
    db = SessionLocal()
    try:
        added = 0
        for keyword, topic, etype, industry in SEED_TOPIC_MAP:
            exists = db.execute(
                select(NewsTopicMap).where(NewsTopicMap.keyword == keyword,
                                           NewsTopicMap.topic == topic)
            ).scalar_one_or_none()
            if exists:
                continue
            db.add(NewsTopicMap(
                keyword=keyword, topic=topic, event_type=etype,
                industry_hint=industry, hit_count=0,
                last_updated=dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ))
            added += 1
        db.commit()
        return added
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("题材映射种子失败: %s", exc)
        return 0
    finally:
        db.close()
