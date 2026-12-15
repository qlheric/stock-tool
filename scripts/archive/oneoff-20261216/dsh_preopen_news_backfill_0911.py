# -*- coding: utf-8 -*-
"""分级补拉：快讯立即补（幂等）。断网窗口 08:30 批量丢失，按 recovery skill §1 补。"""
import sys, json
sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
import os
os.chdir(r"G:\workagent1\stock-tool\backend")

from app.core.database import SessionLocal
from app.models.news_flash import NewsFlash
from app.services.fetch_news_flash_service import update_news_flash

before = None
db = SessionLocal()
try:
    before = db.query(NewsFlash).count()
    mx = db.query(NewsFlash).order_by(NewsFlash.publish_time.desc()).first()
    before_max = mx.publish_time if mx else None
finally:
    db.close()

print("补拉前：总数=%s，最新=%s" % (before, before_max))
res = update_news_flash(limit=200)
print("update_news_flash 返回:", res)

db = SessionLocal()
try:
    after = db.query(NewsFlash).count()
    mx = db.query(NewsFlash).order_by(NewsFlash.publish_time.desc()).first()
    print("补拉后：总数=%s，最新=%s" % (after, mx.publish_time if mx else None))
    rows = (db.query(NewsFlash).filter(NewsFlash.publish_time >= "2026-09-11")
            .order_by(NewsFlash.publish_time.desc()).limit(6).all())
    for r in rows:
        print("  ", r.publish_time, (r.title or "")[:38])
finally:
    db.close()
