"""回填情绪历史：最近 10 个交易日 calc_emotion + save_emotion（赚钱效应趋势数据）。"""
import sqlite3

from app.services.emotion_service import calc_emotion, save_emotion

con = sqlite3.connect(r"G:/workagent1/stock-tool/data/stock_tool.db")
dates = [r[0] for r in con.execute("SELECT DISTINCT trade_date FROM kline_daily ORDER BY trade_date DESC LIMIT 10").fetchall()]
con.close()
print("回填日期:", dates)
for d in dates:
    try:
        r = calc_emotion(d)
        save_emotion(r)
        print(d, "score=", r.get("emotion_score"), "phase=", r.get("emotion_phase"), "prev=", r.get("prev_limit_up_avg_pct"))
    except Exception as exc:  # noqa: BLE001
        print(d, "FAIL", exc)
print("done")
