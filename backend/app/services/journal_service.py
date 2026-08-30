"""P3 交易日记服务：日记 CRUD + 复盘统计。

纯函数 journal_stats 不依赖数据库，可直接单测；DB 函数统一走 SessionLocal
（测试 monkeypatch 到内存库）。
"""
import datetime as dt

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.journal import TradeJournal

logger = get_logger("journal_service", "data")


# ---------------- 纯函数（可单测） ----------------

def journal_stats(rows: list[dict]) -> dict:
    """复盘统计：胜率 / 平均盈亏 / 最大连续亏损 / 当前连亏（负号表盈利连）。

    pnl_pct 为 None 的行不计入统计；空列表返回全 0 骨架。
    """
    vals = [r.get("pnl_pct") for r in rows if r.get("pnl_pct") is not None]
    total = len(vals)
    if total == 0:
        return {
            "total": 0, "win_count": 0, "loss_count": 0, "win_rate": 0.0,
            "avg_pnl": 0.0, "total_pnl": 0.0, "best": 0.0, "worst": 0.0,
            "max_loss_streak": 0, "current_streak": 0,
        }

    win_count = sum(1 for v in vals if v > 0)
    loss_count = sum(1 for v in vals if v < 0)
    total_pnl = sum(vals)

    # 最长连续亏损笔数
    max_loss_streak = 0
    cur = 0
    for v in vals:
        if v < 0:
            cur += 1
            max_loss_streak = max(max_loss_streak, cur)
        else:
            cur = 0

    # 最近连续：尾部亏损连 → 正数；尾部盈利连 → 负数；尾部平盘 → 0
    if vals[-1] < 0:
        n = 0
        for v in reversed(vals):
            if v < 0:
                n += 1
            else:
                break
        current_streak = n
    elif vals[-1] > 0:
        n = 0
        for v in reversed(vals):
            if v > 0:
                n += 1
            else:
                break
        current_streak = -n
    else:
        current_streak = 0

    return {
        "total": total,
        "win_count": win_count,
        "loss_count": loss_count,
        "win_rate": round(win_count / total * 100, 2),
        "avg_pnl": round(total_pnl / total, 2),
        "total_pnl": round(total_pnl, 2),
        "best": max(vals),
        "worst": min(vals),
        "max_loss_streak": max_loss_streak,
        "current_streak": current_streak,
    }


def loss_attribution(rows: list[dict]) -> dict:
    """亏损归因聚合：亏损笔数占比、平均亏损、按操作/情绪/亏损幅度分布、高频 lesson。

    只统计亏损记录（pnl_pct < 0）；pnl_pct 为 None 的行不计入盈亏统计但计入 total。
    空输入返回全 0 骨架。
    """
    total = len(rows)
    # 只取亏损记录（pnl_pct < 0；None 不算盈亏）
    losses = [r for r in rows if r.get("pnl_pct") is not None and r.get("pnl_pct") < 0]
    loss_count = len(losses)

    result = {
        "total": total,
        "loss_count": loss_count,
        "loss_pct": 0.0,
        "total_loss": 0.0,
        "avg_loss": 0.0,
        "by_action": {},
        "by_mood": {},
        "loss_size": {"small": 0, "mid": 0, "big": 0},
        "top_lessons": [],
    }
    if loss_count == 0:
        return result

    total_loss = sum(r["pnl_pct"] for r in losses)
    result["total_loss"] = round(total_loss, 2)
    result["avg_loss"] = round(total_loss / loss_count, 2)
    result["loss_pct"] = round(loss_count / total * 100, 2)

    # 按操作分组（键只含实际出现的 action）
    action_sum: dict = {}
    action_cnt: dict = {}
    for r in losses:
        a = r.get("action")
        if a is None:
            continue
        action_sum[a] = action_sum.get(a, 0.0) + r["pnl_pct"]
        action_cnt[a] = action_cnt.get(a, 0) + 1
    by_action = {
        a: {"count": action_cnt[a], "avg": round(action_sum[a] / action_cnt[a], 2)}
        for a in action_cnt
    }
    result["by_action"] = by_action

    # 亏损时情绪分布（键为出现过的 mood 1-5）
    mood_sum: dict = {}
    mood_cnt: dict = {}
    for r in losses:
        m = r.get("mood")
        if m is None:
            continue
        mood_sum[m] = mood_sum.get(m, 0.0) + r["pnl_pct"]
        mood_cnt[m] = mood_cnt.get(m, 0) + 1
    by_mood = {
        m: {"count": mood_cnt[m], "avg": round(mood_sum[m] / mood_cnt[m], 2)}
        for m in mood_cnt
    }
    result["by_mood"] = by_mood

    # 亏损幅度三档：小亏(>-3%) / 中亏(-3~-7%) / 大亏(<-7%)
    small = mid = big = 0
    for r in losses:
        p = r["pnl_pct"]
        if p > -3:
            small += 1
        elif p >= -7:
            mid += 1
        else:
            big += 1
    result["loss_size"] = {"small": small, "mid": mid, "big": big}

    # 高频 lesson：去重后按次数取前 3（空 lesson 不统计）
    lesson_cnt: dict = {}
    for r in losses:
        lesson = (r.get("lesson") or "").strip()
        if not lesson:
            continue
        lesson_cnt[lesson] = lesson_cnt.get(lesson, 0) + 1
    top = sorted(lesson_cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    result["top_lessons"] = [text for text, _ in top]

    return result


# ---------------- DB 函数 ----------------

def _to_dict(r: TradeJournal) -> dict:
    """ORM 行 → dict（字段与模型一致）。"""
    return {
        "id": r.id, "trade_date": r.trade_date, "symbol": r.symbol, "name": r.name,
        "action": r.action, "price": r.price, "qty": r.qty, "pnl_pct": r.pnl_pct,
        "logic": r.logic, "review": r.review, "lesson": r.lesson, "mood": r.mood,
        "created_at": r.created_at,
    }


def list_journals(limit: int = 100, action: str = "") -> list[dict]:
    """日记列表：trade_date 降序、id 降序；action 非空则过滤。"""
    db = SessionLocal()
    try:
        q = db.query(TradeJournal)
        if action:
            q = q.filter(TradeJournal.action == action)
        rows = q.order_by(TradeJournal.trade_date.desc(), TradeJournal.id.desc()).limit(limit).all()
        return [_to_dict(r) for r in rows]
    finally:
        db.close()


def create_journal(**fields) -> dict:
    """新建日记，created_at 自动填当前时间。"""
    db = SessionLocal()
    try:
        row = TradeJournal(**fields)
        row.created_at = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        db.add(row)
        db.commit()
        db.refresh(row)
        logger.info("创建交易日记 #%d: %s %s", row.id, row.symbol, row.action)
        return _to_dict(row)
    finally:
        db.close()


def update_journal(journal_id: int, **fields) -> dict | None:
    """更新日记：只更新存在的字段。不存在返回 None。"""
    db = SessionLocal()
    try:
        row = db.get(TradeJournal, journal_id)
        if row is None:
            return None
        for k, v in fields.items():
            if hasattr(row, k):
                setattr(row, k, v)
        db.commit()
        db.refresh(row)
        return _to_dict(row)
    finally:
        db.close()


def delete_journal(journal_id: int) -> bool:
    """删除日记。存在并删除返回 True，否则 False。"""
    db = SessionLocal()
    try:
        row = db.get(TradeJournal, journal_id)
        if row is None:
            return False
        db.delete(row)
        db.commit()
        return True
    finally:
        db.close()


def get_journal_stats(days: int = 90) -> dict:
    """近 N 天（trade_date >= 今天-N）的日记 → 复盘统计。"""
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = db.query(TradeJournal).filter(TradeJournal.trade_date >= cutoff).all()
        return journal_stats([_to_dict(r) for r in rows])
    finally:
        db.close()


def get_loss_attribution(days: int = 180) -> dict:
    """近 N 天（trade_date >= 今天-N）的日记 → 亏损归因聚合。"""
    cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    db = SessionLocal()
    try:
        rows = db.query(TradeJournal).filter(TradeJournal.trade_date >= cutoff).all()
        return loss_attribution([_to_dict(r) for r in rows])
    finally:
        db.close()
