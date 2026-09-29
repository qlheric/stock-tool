"""回填情绪历史：最近 10 个交易日 calc_emotion + save_emotion（赚钱效应趋势数据）。

⚠️ 2026-09-29：**乐咕三列（上涨/下跌/活跃度）不可回溯** ⇒ 历史日不再写这三列
（乐咕 `stock_market_activity_legu()` 无 trade_date 入参，取的是"当刻实时快照"；
现由 `_get_activity(trade_date)` 对历史日直接返回空来保证，落库值为 NULL）。

⚠️⚠️ 2026-09-29 **守卫已加**（skill §18.2 戒律"取不到值保持原值"）：`save_emotion` 是
**无条件赋值**，所以落库前先读该日现有行，对**乐咕三列（up_count/down_count/activity）**
若新值为 `None` ⇒ **沿用库内原值**（库内也为空才留空），**绝不用 NULL 覆盖已有真值**
（09-22/09-23/09-24/09-28 等行已有当晚 20:15 采到的真值，如 09-22 = 2374/3031/43.9）。
循环结构与其它列的处理不变。
"""
import sqlite3

from app.services.emotion_service import calc_emotion, save_emotion

DB = r"G:/workagent1/stock-tool/data/stock_tool.db"
LEGU_COLS = ("up_count", "down_count", "activity")

con = sqlite3.connect(DB)
dates = [r[0] for r in con.execute("SELECT DISTINCT trade_date FROM kline_daily ORDER BY trade_date DESC LIMIT 10").fetchall()]
con.close()
print("回填日期:", dates)
for d in dates:
    try:
        r = calc_emotion(d)
        # 2026-09-29 DSH 裁定：乐咕三列"取不到值保持原值" —— 先读该日现有行，新值为 None
        # 时沿用库内原值（原值也为空才留空），绝不用 NULL 覆盖已有真值。只读连接。
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        try:
            row = con.execute(
                f"SELECT {', '.join(LEGU_COLS)} FROM emotion_daily WHERE trade_date=?", (d,)
            ).fetchone()
        finally:
            con.close()
        if row:
            for col, old in zip(LEGU_COLS, row):
                if r.get(col) is None and old is not None:
                    r[col] = old
        save_emotion(r)
        print(d, "score=", r.get("emotion_score"), "phase=", r.get("emotion_phase"), "prev=", r.get("prev_limit_up_avg_pct"))
    except Exception as exc:  # noqa: BLE001
        print(d, "FAIL", exc)
print("done")
