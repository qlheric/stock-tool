"""大单（big_deal）读取守卫：下游聚合（求和/计数/均价）前，丢掉「页整段复现」的重复行。

背景
----
上游按 50 行一页顺序抓 100 页再 concat（库内实证：每交易日恰 5000 行 = 100 x 50，
按 50 行切块时块内成交时间 100% 严格降序），同一笔大单会被两次分页请求重复送达
=> 库内跨页重复 16036 行（全表 10.7%）。写入侧已修（`fund_adapter._dedupe_big_deals`），
但**存量行仍在库**，故给读取侧加守卫。

保守判据（老大 2026-10-03 批「要加」；只去**可确证**的跨页形态）
--------------------------------------------------------------
在**同一交易日的写入序帧**里，**连续 >= 50 行逐字重复的整段**复现时，丢弃后出现的那一段。
长度 < 50 的重复**一律保留**。

边界（刻意保留，不许为「统一」而破坏语义）
------------------------------------------
1. 同秒还存在别的价量组合的**小段**重复一律保留 —— 库内实证：含重复的 (同页,同股,同秒)
   组里 80.6%（932/1156）该秒还有别的不同价量组合；最极端样本 `688981/2026-08-14
   15:00:01` 单秒有 23 个不同价量且买卖方向齐全 => 那是**真实多笔**，删了就是丢数据。
2. 任何 < 50 行的重复段（含逐字重复对）保留 => 真多笔不会被误伤（红绿脚本的阳性对照即此）。

为什么判据必须落在**帧**上（实测，2026-10-03）
----------------------------------------------
读取路径是**按股票**取窗口（`WHERE symbol=? ORDER BY trade_time DESC LIMIT 20/50`），
而一页 50 行摊给多只股 => 单股窗口内不存在 >= 50 的重复段。实测 3968 个真实读取窗口，
「窗口内最大连续逐字重复段长」分布 = {0:1611, 1:1749, 2:523, 3:74, 4:6, 5:1, 7:1, 9:2, 11:1}
—— 全部 < 50；且读取序按 trade_time DESC 会把同一秒的两份拷贝**交错**排列，整段结构
被排序打散（实证：抽样股窗口内重复标记 max 连续段长 = 1~2）。
=> 在窗口上直接调用本守卫是**安全 no-op**（不是恒真判据：判据按原样实现，给帧就生效）；
   有效形态是「按交易日取回写入序帧 -> 判段 -> 丢弃 id 集合」，读路径只负责过滤。

缓存
----
键 = 交易日，值 = (取帧时刻, 应丢弃 id 集合)，TTL 120s。
ponytail: 帧在盘中会被 `upsert_big_deals`（先删当日再插）重写，TTL 只用于兜住这一窗口；
历史日帧不再变化，TTL 到期只多一次取帧、不会误删（id 唯一且指向该日真实行）。
"""

from __future__ import annotations

import time

# 注：ORM 依赖（sqlalchemy / BigDeal）刻意放在函数内 import —— 本模块的纯判据部分
# （`repeated_run_drops` / `filter_big_deal_dicts`）被 `app/signals/dimensions.py` 引用，
# 该模块是纯信号逻辑，不该在 import 期就被 ORM 拖进来。

# 重复整段的最小长度：一页恰 50 行，故「整段复现」= 50 行
MIN_RUN = 50
# 帧缓存存活秒数（兜住盘中重写窗口）
_TTL_SECONDS = 120.0
# 参与「逐字重复」比较的业务列（与 fund_adapter._dedupe_big_deals 的键一致）
_FIELDS = ("trade_time", "symbol", "name", "price", "vol", "amount", "deal_type")

# day -> (monotonic 取帧时刻, 应丢弃 id 集合)
_frame_cache: dict[str, tuple[float, frozenset]] = {}


def _run_drops(keys: list[tuple], min_run: int) -> list[int]:
    """帧序 key 序列里「连续 >= min_run 行逐字重复的整段」的**后现段**下标（升序）。"""
    n = len(keys)
    seen: dict[tuple, int] = {}
    drops: list[int] = []
    i = 0
    while i + min_run <= n:
        gram = tuple(keys[i : i + min_run])
        j = seen.get(gram)
        if j is None:
            seen[gram] = i
            i += 1
            continue
        # 命中：向后延伸最长匹配（不越过首次出现的位置，避免重叠误判）
        run = min_run
        while i + run < n and j + run < i and keys[i + run] == keys[j + run]:
            run += 1
        drops.extend(range(i, i + run))
        i += run
    return drops


def _key_of(row) -> tuple:
    return tuple(getattr(row, f) for f in _FIELDS)


def repeated_run_drops(rows: list, min_run: int = MIN_RUN) -> list[int]:
    """纯函数：写入序帧里应丢弃的行下标。

    :param rows: 帧内行对象（须有 `_FIELDS` 列），**顺序必须 == 写入序（id 序）**。
    :return: 后现段下标（升序）；长度 < min_run 的重复段不返回（真多笔）。
    """
    return _run_drops([_key_of(r) for r in rows], min_run)


def drop_ids_for_day(db, day: str) -> frozenset:
    """某交易日「整段复现」应丢弃的行 id 集合（带 TTL 缓存）。"""
    now = time.monotonic()
    hit = _frame_cache.get(day)
    if hit is not None and now - hit[0] < _TTL_SECONDS:
        return hit[1]
    from sqlalchemy import select  # 局部 import：保持模块 import 期不依赖 ORM

    from app.models.fundflow import BigDeal

    frame = (
        db.execute(
            select(BigDeal).where(BigDeal.trade_time.like(f"{day}%")).order_by(BigDeal.id)
        )
        .scalars()
        .all()
    )
    ids = frozenset(frame[k].id for k in repeated_run_drops(frame))
    _frame_cache[day] = (now, ids)
    return ids


def filter_big_deals(db, deals):
    """读路径入口：丢掉跨页「整段复现」的重复行（保序，返回新列表）。

    入参必须是 ORM 行（需要 `.id` 与 `.trade_time`）。**长度 < 50 行的窗口是无损 no-op**。
    """
    rows = list(deals)
    if not rows:
        return rows
    drop: set = set()
    for day in {r.trade_time[:10] for r in rows if getattr(r, "trade_time", None)}:
        drop |= drop_ids_for_day(db, day)
    if not drop:
        return rows
    return [r for r in rows if r.id not in drop]


def filter_big_deal_dicts(rows: list[dict]) -> list[dict]:
    """字典形态的守卫（聚合点自保）：同一保守判据。

    字典无 id，故只有当本列表**自身已构成写入序帧**时才有意义；对 <= 50 行的读取窗口
    恒为无损 no-op（判据要求 >= 50 行整段）。聚合点（`signals/dimensions.py`）用它兜底，
    正常数据已由查询侧（`filter_big_deals`）守卫过。
    """
    if len(rows) < MIN_RUN:
        return rows
    drop = set(_run_drops([tuple(r.get(f) for f in _FIELDS) for r in rows], MIN_RUN))
    if not drop:
        return rows
    return [r for k, r in enumerate(rows) if k not in drop]
