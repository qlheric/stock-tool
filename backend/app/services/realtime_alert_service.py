"""秒级实时预警服务（2026-09-22 立）—— 白名单秒级轮询，实时价判止损。

历史问题（诊断于 2026-09-22 · **2026-10-04 已消，见下行注记**）：
  - 当时 `alert_service._evaluate_rule` / `position_signal_service` 判的是 `KlineDaily.close`（日K收盘价），
    盘中每 3 分钟扫一次、读的却是上一交易日收盘价 = 「盘后信号 + 盘中空扫」，止损晚一步。
  - **⚠️ 本段为历史留档（2026-10-04 DSH 注）：`AlertRule` 价格类规则已接实时链** —— `alert_service.get_price_for_alert()` **实时优先**（腾讯 qt 秒级源）、失败才降级日K并强制标注（`price_source`／`price_ts`），判定分支见 `alert_service.py:237-251`（派单 `20261002-2221`）。**不要再据本段判断当前行为。**
  - 秒级腾讯源（`tencent_quote_adapter`，2s 滚动、一次批量约 50ms、88 字段）**现成，但没接进预警链**。

本服务：白名单（止损盯盘 + 持仓，几十只）秒级拉实时价 → 实时判止损 → 触发即推送。
纪律（老大 2026-09-22）：**白名单（少），不全市场秒级**——避免打爆源 + 被风控。

反前视：本服务是**实时链路**，只用「此刻」的实时行情判「此刻」是否跌破止损，不预测、不回看。
"""

from __future__ import annotations

import datetime as dt
import functools
import traceback

from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.alert import AlertRecord
from app.models.real_position import RealPosition
from app.models.sim import SimPosition

logger = get_logger("realtime_alert", "data")

# 白名单类别（用于展示与统计）
WATCH_STOP = "stop"

# 心跳明细最多打多少只（派单 `20260924-1100` §二.1：行数受控，超出截断并报「余 N 只」）
MAX_DETAIL = 10


def _fmt_dist(dist_pct) -> str:
    """距离文本。`None`（无价/止损为 0）⇒ 显式 `—`，**不编数**。"""
    return "—" if dist_pct is None else f"{dist_pct:+.2f}%"


def _detail_lines(out: dict) -> list[str]:
    """把心跳读数摊成「可审计的明细行」（派单 `20260924-1100` §二.1 核心）。

    为什么必须有：汇总行 `triggered=0` 有**两种同形的含义** ——
    「真的都没跌破」与「又静默失效了」，从日志上分不出来（昨夜 P0 的残余面）。
    明细把「0」变成**可核的 0**：每只票的现价 / 止损 / 距离都摊在日志上。

    三态显式：
      · 有价 ⇒ `现价 / 止损 / 距止损 ±x%`；
      · 距离为负（已跌破却未进 `hits`）⇒ 追加 `⚠已跌破未触发`（**那是真 bug 的形状**，
        日志通道无 ANSI 颜色，故用可 grep 的显式标记代替「标红」）；
      · 无价 ⇒ `无实时行情（未覆盖）`，**不省略**（缺的票静默消失 = 又一处不可审计）。
    """
    details = out.get("detail")
    if details is None:
        # 缺字段倾向报坏（与 `_heartbeat_logged` 同一取向）：明细缺失本身要被看见
        return ["覆盖明细：缺失（detail 字段未生成）"]
    covered, expected = out.get("covered"), out.get("expected")
    # 已触发的票（**哨兵判据的另一半**）：`⚠已跌破未触发` 只在「距离为负 **却没进 hits**」时亮。
    # 当前实现下 `dist < 0 ⟺ price < stop ⟺ 进 hits`（同一次循环、同一条式子）⇒ **恒不亮**；
    # 它的价值是**哨兵** —— 将来若有人给 `hits` 加过滤/容差/白名单，这行会当场亮出来，
    # 而不是让「已跌破却静默不报」继续与「没跌破」长得一模一样。
    triggered = {h.get("ts_code") for h in (out.get("hits") or [])}
    lines = [f"覆盖明细（{covered}/{expected} 只）："]
    for d in details[:MAX_DETAIL]:
        if d.get("no_quote"):
            lines.append(f"  {d['ts_code']} 无实时行情（未覆盖）")
            continue
        broken_silently = (d["dist_pct"] is not None and d["dist_pct"] < 0
                           and d["ts_code"] not in triggered)
        flag = "  ⚠已跌破未触发" if broken_silently else ""
        lines.append(
            f"  {d['ts_code']} {d.get('name') or ''} 现价 {d['price']:.2f} / "
            f"止损 {d['stop']:.2f} / 距止损 {_fmt_dist(d['dist_pct'])}{flag}"
        )
    if len(details) > MAX_DETAIL:
        lines.append(f"  …余 {len(details) - MAX_DETAIL} 只")
    priced = [d for d in details if d.get("dist_pct") is not None]
    if priced:
        nearest = min(priced, key=lambda d: d["dist_pct"])
        lines.append(f"最贴近止损的一只：{nearest['ts_code']} 距 {_fmt_dist(nearest['dist_pct'])}")
    return lines


def _source_lines(out: dict) -> list[str]:
    """期望来源行（派单 `20260924-1100` §二.2）：`expected` 自己也要可审计。

    实测（`2026-09-24 11:0x`）：`real_position` **0 行**、`sim_position` 仅 **1 行且 closed**，
    而心跳报 `expected=5` ⇒ 若不标来源，「期望 5 只」与「静默少算了」同样无法区分。
    """
    src = out.get("sources")
    if src is None:
        return ["期望来源：缺失（sources 字段未生成）"]
    if not src:
        return ["期望来源：（无）"]
    tally: dict[str, int] = {}
    for v in src.values():
        tally[v] = tally.get(v, 0) + 1
    parts = " ".join(f"{k}x{v}" for k, v in sorted(tally.items()))
    return [f"期望来源（{len(src)} 只）：{parts}"]


def build_watchlist(db=None) -> dict:
    """组装白名单：**当前持仓（真实+模拟）+ 今日候选精选**，各自止损价。

    收敛原则（老大 2026-09-22「人力可操作」）：秒级盯的是「持仓 + 今日候选」（通常 5~10 只），
    **不是「所有历史止损规则」**（实测 312 只 = 每次选股自动建规则累积的债，不该全进秒级白名单）。

    返回 {"codes": [...], "stops": {ts_code: 止损价}, "sources": {ts_code: 来源}}
    """
    own_db = db is None
    if own_db:
        db = SessionLocal()
    try:
        stops: dict[str, float] = {}
        sources: dict[str, str] = {}
        # 1. 真实持仓（有止损价的）
        for p in db.execute(select(RealPosition).where(RealPosition.status == "open")).scalars().all():
            if p.stop_price is not None and p.ts_code not in stops:
                stops[p.ts_code] = float(p.stop_price)
                sources[p.ts_code] = "真实持仓"
        # 2. 模拟持仓
        for p in db.execute(select(SimPosition).where(SimPosition.status == "open")).scalars().all():
            if p.stop_price is not None and p.ts_code not in stops:
                stops[p.ts_code] = float(p.stop_price)
                sources[p.ts_code] = "模拟持仓"
        # 3. 今日候选精选（人力可操作 top 5）
        try:
            from app.services.ultimate_strategy_service import select_top_n

            for r in select_top_n(None, 5):
                ts = r.ts_code or r.symbol
                if ts and r.stop_price is not None and ts not in stops:
                    stops[ts] = float(r.stop_price)
                    sources[ts] = "今日候选"
        except Exception as exc:  # noqa: BLE001
            logger.warning("今日候选组装失败（跳过）: %s", exc)
        return {"codes": list(stops.keys()), "stops": stops, "sources": sources}
    finally:
        if own_db:
            db.close()


def _heartbeat_logged(fn):
    """秒级预警**每轮必写**的心跳留痕（DSH `20260923-1610` §二·硬要求 2）。

    为什么必须「每轮都写」而不是「只在坏时写 warning」：**只在坏时出现的证据没有区分力**
    —— 「今天 0 行」既可能是没坏、也可能是这段代码根本没跑到。⇒ 让「坏掉」表现为
    **该来的行没来**，而不是「多了一行红的」。字段顺序固定，供心跳接口正则解析。

    缺字段时**倾向报坏**（`failed` 默认 1 / `degraded` 默认 True），不倾向报绿。
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            out = fn(*args, **kwargs)
        except BaseException:
            # 未预期异常也要留痕：否则「轮次凭空少了一行」无从归因
            one_line = traceback.format_exc(limit=1).strip().replace("\n", " ")
            logger.info(
                "心跳 realtime_alert checked=0 triggered=0 failed=1 degraded=True"
                " covered=0 expected=0 note=%s",
                one_line,
            )
            raise
        # `covered` / `expected`（2026-09-24 派单 `20260924-0011` 追加）：
        # **判据一字未改** —— 只是把 `degraded` 那条判据**已经算过的两个中间量**
        # （`len(quotes)` / `len(symbols)`）暴露到同一行留痕里，供心跳接口读出
        # 「本轮到底覆盖了几只票」。缺字段时**不打 0**（打 `None`）⇒ 解析端得 unknown，
        # 守住「未知必须是未知」；若在此编 0 就与「真覆盖 0 只」长得一模一样。
        logger.info(
            "心跳 realtime_alert checked=%s triggered=%s failed=%s degraded=%s"
            " covered=%s expected=%s\n%s",
            out.get("checked", 0),
            out.get("triggered", 0),
            int(out.get("failed", 1)),
            bool(out.get("degraded", True)),
            out.get("covered"),
            out.get("expected"),
            # 明细与来源（派单 `20260924-1100` §二.1/§二.2）**并入同一条记录**：
            # ① 契约：`test_heartbeat_overview.py::test_心跳_成功轮也必须写` 判「一轮 = 一条日志
            #   记录」（我第一版逐行各发一次 ⇒ 一条变 3 条 ⇒ 当场打红 #11 单已验收的判据）；
            # ② 语义：一次调用 = 一轮，明细本就属于这一轮，不该独立成轮；
            # ③ 汇总首行**一字未改**（下游接口按固定字段正则解析），明细另起行 ⇒ 新判据可 grep。
            # ⚠ 覆盖率 100% 时**也打**（覆盖 ≠ 有效：全绿正是最需要可审计的时候）。
            "\n".join(_source_lines(out) + _detail_lines(out)),
        )
        return out

    return wrapper


@_heartbeat_logged
def check_realtime_alerts(push: bool = True, db=None) -> dict:
    """秒级预警：拉白名单实时价，判止损（实时价 ≤ 止损价），触发即推送 + 落记录。

    返回 {"checked": 监控数, "triggered": 触发数, "hits": [...], "note": ...}
    内部异常一律吞掉记日志（预警是旁路，不得打挂主链）。
    """
    own_db = db is None
    if own_db:
        db = SessionLocal()
    try:
        wl = build_watchlist(db)
        codes, stops = wl["codes"], wl["stops"]
        sources = wl.get("sources") or {}
        if not codes:
            return {"checked": 0, "triggered": 0, "hits": [], "failed": 0, "degraded": False,
                    "covered": 0, "expected": 0, "detail": [], "sources": {},
                    "note": "白名单为空（无止损规则）"}

        # 实时拉价（腾讯 qt 秒级源）
        # ⚠ 口径：适配器只认「6 位裸码 or sh/sz/bj 前缀」，**不认 `.SZ/.SH/.BJ` 后缀**；
        #    白名单给的是 ts_code 全形（build_watchlist 来自持仓表）。
        #    2026-09-23 P0：传全形 ⇒ 腾讯返回 0 条 ⇒ qmap 空 ⇒ 下面全员 `continue`
        #    ⇒ triggered 恒为 0（预警自上线起从未生效，且不抛异常、日志全绿）。
        #    故此处**一律去后缀**；裸码由 normalize_code 自己补前缀（北交所 920xxx → bj 亦安全）。
        symbols = [c.split(".")[0] for c in codes]
        try:
            from app.collectors.tencent_quote_adapter import TencentQuoteAdapter

            quotes = TencentQuoteAdapter().get_quotes(symbols)
        except Exception as exc:  # noqa: BLE001
            logger.warning("实时行情拉取失败（本轮跳过）: %s", exc)
            return {"checked": len(codes), "triggered": 0, "hits": [], "failed": 1, "degraded": True,
                    "covered": 0, "expected": len(symbols), "sources": sources,
                    "detail": [{"ts_code": c, "name": None, "price": None,
                                "stop": stops[c], "dist_pct": None, "no_quote": True} for c in codes],
                    "note": f"行情失败: {exc}"}

        # 留痕（本次事故的真病根是「静默」而非「算错」）：返回空 / 少于请求数必须报警。
        # 适配器对非法代码**返回空列表而不抛异常** ⇒ 上面的 except 永远不触发 ⇒ 必须在此兜底。
        degraded = None
        if not quotes:
            degraded = f"行情返回空（请求 {len(symbols)} 只）"
        elif len(quotes) < len(symbols):
            got = {str(q.get("symbol") or "") for q in quotes}
            missing = [s for s in symbols if s not in got]
            degraded = f"行情缺 {len(missing)} 只（请求 {len(symbols)} / 返回 {len(quotes)}）: {missing}"
        if degraded:
            logger.warning("实时行情不完整 ⇒ 本轮预警可能漏判: %s", degraded)

        qmap: dict[str, dict] = {}
        for q in quotes:
            sym = str(q.get("symbol") or "")
            if sym:
                qmap[sym] = q

        now = dt.datetime.now()
        now_s = now.strftime("%Y-%m-%d %H:%M:%S")
        hits: list[dict] = []
        details: list[dict] = []
        for ts_code, stop in stops.items():
            symbol = ts_code.split(".")[0]
            q = qmap.get(symbol)
            if q is None or q.get("close") is None:
                # 缺价的票**照样进明细**（列成「无实时行情」）：漏掉它 = 静默少一只，
                # 正是本单要治的「不可审计」（`degraded` 只报缺了几只，不报是哪只的持仓语境）
                details.append({"ts_code": ts_code, "name": None, "price": None,
                                "stop": stop, "dist_pct": None, "no_quote": True})
                continue
            price = float(q["close"])
            # 止损为 0/空 ⇒ 距离无量纲意义，报 `—` 而不是编一个数（守「未知必须是未知」）
            dist_pct = ((price - stop) / stop * 100.0) if stop else None
            details.append({"ts_code": ts_code, "name": q.get("name") or "", "price": price,
                            "stop": stop, "dist_pct": dist_pct, "no_quote": False})
            if price <= stop:
                hits.append({
                    "ts_code": ts_code,
                    "symbol": symbol,
                    "name": q.get("name") or "",
                    "price": price,
                    "stop": stop,
                    "pct_chg": q.get("pct_chg"),
                    "time": q.get("time") or "",
                })

        # 落记录（幂等：同一 ts_code 当日已写过 [实时止损] 则跳过）
        today = now.date().isoformat()
        written = 0
        for h in hits:
            try:
                exists = db.execute(
                    select(AlertRecord).where(
                        AlertRecord.ts_code == h["ts_code"],
                        AlertRecord.content.like("[实时止损]%"),
                        AlertRecord.triggered_at.like(f"{today}%"),
                    )
                ).scalars().first()
                if exists:
                    continue
                db.add(AlertRecord(
                    rule_id=0,
                    ts_code=h["ts_code"],
                    content=(f"[实时止损]{h['name']}({h['symbol']}) 现价 {h['price']:.2f} "
                             f"跌破止损 {h['stop']:.2f}（{h['time']}）"),
                    triggered_at=now_s,
                    status="created",
                ))
                written += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("实时预警落库失败 %s: %s", h["ts_code"], exc)
        if written:
            try:
                db.commit()
            except Exception as exc:  # noqa: BLE001
                logger.warning("实时预警提交失败: %s", exc)

        # 推送
        if push and hits:
            try:
                from app.services.push_service import push_message

                shown = hits[:5]
                lines = [f"⚠ 实时止损预警（{now_s}）"]
                for h in shown:
                    lines.append(f"  {h['name']}({h['symbol']}) 现价 {h['price']:.2f} ≤ 止损 {h['stop']:.2f}")
                lines.append("→ 按纪律：跌破止损无条件离场（少亏优先），反弹不恋战。")
                # 2026-10-02 派单 §A3：标题固定 + 内容随标的变 ⇒ 必须按**标的**分去重键，
                # 否则当天只有第一只票的止损预警能送达（其余被「同日+标题」误判重复而漏推）。
                # 口径与上方 AlertRecord 的「同 ts_code + 同日」幂等一致；正文含 now_s 故不能按内容哈希。
                push_message("实时止损预警", "\n".join(lines),
                             dedup_suffix="+".join(sorted(h["ts_code"] for h in shown)))
            except Exception as exc:  # noqa: BLE001
                logger.warning("实时预警推送失败: %s", exc)

        # `covered` / `expected` 与上面 `degraded` 的判据**共用同一次测量**
        # （`len(quotes)` / `len(symbols)`）⇒ 恒有 `degraded == (covered < expected)`，
        # 这正是派单硬要求 2「判据同源」的可核形式（另写一套判据必被此恒等式抓出）。
        out = {"checked": len(codes), "triggered": len(hits), "hits": hits, "written": written,
               "failed": 0, "degraded": bool(degraded),
               "covered": len(quotes), "expected": len(symbols),
               "detail": details, "sources": sources}
        if degraded:
            out["note"] = degraded  # 行情不完整 ⇒ 调用方/巡检可见（不再是"绿着漏报"）
        return out
    finally:
        if own_db:
            db.close()
