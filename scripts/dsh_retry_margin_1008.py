# -*- coding: utf-8 -*-
"""2026-10-08 两融补拉重试（交易所数据夜间/次日可取时补上）。
系统对该表口径为「宁缺毋滥」：三所不全则当日不落库，且入库后永不回补 ⇒
所以只要 SSE 还没出数，就必须反复重试，否则 10-08 永久缺。"""
import os, sys, sqlite3, datetime as dt
BE = r"G:\workagent1\stock-tool\backend"
DB = r"G:\workagent1\stock-tool\data\stock_tool.db"
T = "2026-10-08"
LOG = r"G:\workagent1\logs\retry_margin_1008.log"
sys.path.insert(0, BE); os.chdir(BE)
def n():
    c = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    try:
        return c.execute("select count(*) from margin_detail where trade_date=?", (T,)).fetchone()[0]
    finally:
        c.close()
def log(m):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("%s | %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), m))
before = n()
if before:
    log("已有 %d 行，无需重试" % before); sys.exit(0)
try:
    from app.services.fetch_ext_service import update_margin
    r = update_margin()
    log("调用完成 返回=%s ｜ 前 %d 行 → 后 %d 行" % (r, before, n()))
except Exception as e:
    log("失败：%s" % str(e)[:200])
sys.exit(0 if n() else 1)