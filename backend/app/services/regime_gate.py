"""环境闸门执行器（regime gate executor）—— 2026-09-11 立

背景（本模块要解决的那个问题）：
    `gate_strict` 此前**只被标注、没有执行** —— `three_piece_config.in_gate_stopped()`
    这份判定表写好了，但全仓**无人调用**；选股入口出手那一刻没人查环境
    （CB-Worker 接管 2338 时直报「退潮+冰点期仍照常出手 480 单」；DSH 亲验同结论）。

三条硬约束（P0 派单原文）：
    1. 🔴 环境判定**只用** `regime_service.rolling_regime_series()` 的滚动分位四态
       （250 日窗 / min_periods 60，**反前视**）；严禁全样本分位——实测口径差会让约
       一成左右的判定翻转（见 `full_sample_flip_check()`）。
    2. 🔴 闸门**绑定「策略方向 × 环境态」**，不得写成全局开关 —— 判定表复用
       `three_piece_config.GATE_PROFILES`，本模块**只做执行、不重定义表**。
    3. **先影子、后拦截**：`GATE_SHADOW=True`（默认）只**记录**「本该被拦但实际出手了」的单，
       **不改选股结果**；切真拦截须等影子累积 ≥1 周对照 + DSH/老大拍板。

接入点（单点，不逐个改入口）：
    `shadow_service.apply_direction_shadow()` 是 screener / morning / tail 三入口的**唯一**
    公共咽喉，闸门在那里接入 —— 避免"改一处漏两处"（同族教训：判据写两份必分叉）。
"""
from __future__ import annotations

from app.core.logging import get_logger
from app.services.rate_label import label_only
from app.services.three_piece_config import (
    DIR_FILTER_ACTIVE,
    GATE_PROFILE,
    GATE_SHADOW,
    gate_profile,
    in_gate_stopped,
)

logger = get_logger("regime_gate", "calc")


# ───────────────────────────── 纯函数层（可单测 / 可回放）─────────────────────────────

def evaluate(state: str | None, profile: str | None = None) -> dict:
    """环境态 × 闸门档案 → 放行/拦截判定。

    state=None（滚动分位样本不足 / 取数失败）→ **保守放行**（blocked=False），
    与 `regime_service.position_scale` 的 None 处理口径一致。

    返回 {state, profile, direction, stopped_states, blocked, reason}
    """
    p = gate_profile(profile)
    stopped = tuple(p["stopped_states"])
    if not state:
        return {"state": None, "profile": profile or GATE_PROFILE,
                "direction": p["direction"], "stopped_states": list(stopped),
                "blocked": False, "reason": "环境态未知（样本不足/取数失败）→ 保守放行"}
    blocked = in_gate_stopped(state, profile)
    return {"state": state, "profile": profile or GATE_PROFILE,
            "direction": p["direction"], "stopped_states": list(stopped),
            "blocked": blocked,
            "reason": (f"环境 {state} ∈ {p['direction']} 档案停手态 {list(stopped)} → 拦"
                       if blocked else
                       f"环境 {state} ∉ {p['direction']} 档案停手态 {list(stopped)} → 放行")}


def profile_direction_conflict() -> str | None:
    """自检：闸门档案方向 与 方向过滤开关 是否错配（无冲突返回 None）。

    🔴 为什么必须查这个：判定表是**绑方向**的 —— 低量能反转方向与追涨动量方向的
    最优环境**相反**（追涨型在冰点最优、高潮最差）。方向与档案一旦错配，闸门就会
    砍掉该方向**最好**的环境，比不挂闸门更糟。
    """
    lowturn_on = bool(DIR_FILTER_ACTIVE)          # True = 输出已切低量能方向
    profile_lowturn = gate_profile()["direction"] == "lowturn"
    if lowturn_on and not profile_lowturn:
        return (f"方向过滤已开（DIR_FILTER_ACTIVE=True → 低量能方向），但闸门档案 "
                f"{GATE_PROFILE} 是追涨档 → 会漏剔低量能方向的主要拖累（退潮）")
    if not lowturn_on and profile_lowturn:
        return (f"方向过滤未开（DIR_FILTER_ACTIVE=False → 仍为追涨/动量方向），但闸门档案 "
                f"{GATE_PROFILE} 是低量能档 → 会砍掉追涨型最优环境（冰点）")
    return None


def full_sample_flip_check(stats, window: int = 250, min_periods: int = 60,
                           *, domain: str = "传入样本", how: str | None = None) -> dict:
    """反前视自检：全样本分位 vs 滚动分位 的四态判定翻转量。

    用于给「严禁用全样本分位」提供**可复算的证据**（不是靠纪律口头约束）。
    返回 {n, n_flip, flip_pct, domain, rate_label, examples(前 5 条翻转朝北说明)}

    🔴 F13 域（`20260926-1230` 派单 §一.1）：`flip_pct` 是**随样本域变化**的率
    —— 同一个库、不同切片实测差 `6.9` 倍（`ice_only` 全集 `8.89%` vs B 近期段
    `2.23%`，见 `20260925-1957`）。域此前由形参 `stats` **隐式**决定 ⇒ 返回值
    `flip_pct` 是**域无关 key**，读者拿到数字不知道它属于哪个域。故返回值必须自带：
      - `domain = {name, how, n}`（域名 / 域定义「怎么切」/ 样本量）；
      - `rate_label`：渲染好的 `%@[域=…|定义=…|n=…]`（出口 `app/services/rate_label.py`）。

    `domain` / `how` 由**调用方**给（只有调用方知道 `stats` 是怎么切的）；
    `how` 缺省时按传入样本与窗口参数自动写清「怎么切」，**不许只写名字**。
    """
    from app.services.regime_service import full_sample_regime_series, rolling_regime_series

    roll = rolling_regime_series(stats, window=window, min_periods=min_periods)
    full = full_sample_regime_series(stats)
    fmap = {x["trade_date"]: x["state"] for x in full}
    n = flip = 0
    examples = []
    for r in roll:
        if r["state"] is None:          # 样本不足 → 闸门不生效，不计入
            continue
        n += 1
        fs = fmap.get(r["trade_date"])
        if fs != r["state"]:
            flip += 1
            if len(examples) < 5:
                examples.append(f"{r['trade_date']}: 滚动={r['state']} 全样本={fs} "
                                f"(涨停 {r['limit_up']}, 涨跌家数比 {r['adv_dec']})")
    if not how:                          # 「怎么切」缺省：从传入样本 + 窗参数写清，不许只写名字
        _days = [d for d in (getattr(s, "trade_date", None) for s in stats) if d]
        how = ("stats 原样传入（%d 日%s）；分母=滚动窗 window=%d/min_periods=%d 下 state 非空、"
               "且与全样本分位逐日配对的交易日"
               % (len(stats), "，%s~%s" % (_days[0], _days[-1]) if _days else "", window, min_periods))
    return {"n": n, "n_flip": flip,
            "flip_pct": round(100.0 * flip / n, 2) if n else None,
            "domain": {"name": domain, "how": how, "n": n},
            "rate_label": label_only(domain=domain, how=how, n=n) if n else None,
            "examples": examples}


# ───────────────────────────── 影子落库层（旁路，绝不打挂主链）─────────────────────────────

def record_gate_shadow(db, date: str, strategy: str, items: list[dict],
                       verdict: dict, score_key: str = "score") -> int:
    """把候选的闸门判定落 `regime_gate_shadow`（幂等：同 date+strategy+ts_code 只写一次）。

    记录**全部**候选并打 `blocked` 标记（而非只记被拦的）——这样"本该拦多少单 / 共多少单"
    在同一张表内自洽，报告不必跨表 join，也不受 shadow_pick 是否写入的影响。
    """
    from sqlalchemy import select

    from app.models.regime_gate_shadow import RegimeGateShadow

    written = 0
    for it in items:
        code = str(it.get("ts_code") or "")
        if not code:
            continue
        exists = db.execute(
            select(RegimeGateShadow).where(
                RegimeGateShadow.date == date,
                RegimeGateShadow.strategy == strategy,
                RegimeGateShadow.ts_code == code,
            )
        ).scalar_one_or_none()
        if exists:
            continue

        def _f(v):
            try:
                return float(v) if v is not None else None
            except (TypeError, ValueError):
                return None

        db.add(RegimeGateShadow(
            date=date, strategy=strategy, ts_code=code,
            symbol=str(it.get("symbol") or ""), name=str(it.get("name") or ""),
            score=_f(it.get(score_key)),
            dir_pct=_f(it.get("dir_pct")),
            regime=verdict.get("state"),
            profile=verdict.get("profile"), direction=verdict.get("direction"),
            blocked=1 if verdict.get("blocked") else 0,
            reason=verdict.get("reason"),
        ))
        written += 1
    if written:
        db.commit()
    return written


_UNSET = object()      # 区分「调用方没传 state」与「传了 None（=样本不足）」


def apply_gate_shadow(strategy: str, items: list[dict], score_key: str = "score",
                      date: str | None = None, db=None, state=_UNSET) -> dict:
    """三入口统一闸门接入点：算环境态 → 判定 → 影子落库；**不改选股结果**。

    - `GATE_SHADOW=True`：写影子表并返回判定（调用方**忽略返回值**即可，输出不变）；
    - `GATE_SHADOW=False`：真拦截模式，调用方应据 `blocked` 丢弃候选（**待 DSH 拍板后启用**）；
    - `state` 可由调用方传入（调用方已取过环境态时复用，省掉一次 260 日聚合查询）；
    - 任何异常一律吞掉记日志 —— 闸门是旁路，**绝不能**把主选股链打挂。

    返回 verdict 字典（含 blocked）。
    """
    import datetime as dt

    date = date or dt.date.today().isoformat()
    if not items:
        return {"state": None, "blocked": False, "profile": GATE_PROFILE,
                "reason": "无候选", "shadow": GATE_SHADOW}
    own_db = db is None
    try:
        if own_db:
            from app.core.database import SessionLocal
            db = SessionLocal()
        if state is _UNSET:
            try:
                # 环境态：只用反前视滚动分位（regime_service 内部即 rolling_regime_series）
                from app.services.regime_service import get_market_state

                state = get_market_state(date).get("state")
            except Exception as exc:  # noqa: BLE001
                logger.warning("环境态取数失败（保守放行）: %s", exc)
                state = None
        verdict = {**evaluate(state), "shadow": GATE_SHADOW}
        try:
            n = record_gate_shadow(db, date, strategy, items, verdict, score_key)
            if verdict.get("blocked"):
                logger.info("闸门命中停手态 %s：%s 入口 %d 只候选%s",
                            state, strategy, len(items),
                            "（影子模式·不改输出）" if GATE_SHADOW else "（真拦截）")
            elif n:
                logger.debug("闸门放行 %s 入口 %d 只（环境 %s）", strategy, len(items), state)
        except Exception as exc:  # noqa: BLE001
            logger.warning("闸门影子落库失败（不影响主链）: %s", exc)
        return verdict
    except Exception as exc:  # noqa: BLE001
        logger.warning("闸门执行失败（放行）: %s", exc)
        return {"state": None, "blocked": False, "profile": GATE_PROFILE,
                "reason": f"执行异常→放行: {exc}", "shadow": GATE_SHADOW}
    finally:
        if own_db and db is not None:
            db.close()


# ───────────────────────────── 自检（无框架，assert + demo）─────────────────────────────

def selftest() -> None:
    """跑 `python -m app.services.regime_gate` 即验；逻辑坏掉会在这里炸。"""
    # ① 判定表绑定方向：同一环境态，两个档案结论必须不同
    lt = gate_profile("lowturn")
    mo = gate_profile("momentum")
    assert lt["stopped_states"] != mo["stopped_states"], "两档案停手态必须不同（绑定方向）"
    assert evaluate("冰点", "lowturn")["blocked"] is True
    assert evaluate("冰点", "momentum")["blocked"] is False, "追涨型在冰点是最优环境，不得拦"
    assert evaluate("高潮", "momentum")["blocked"] is True
    assert evaluate("高潮", "lowturn")["blocked"] is False
    # ② 未知态/样本不足 → 保守放行（不得误杀）
    assert evaluate(None)["blocked"] is False
    assert evaluate(None)["state"] is None
    # ③ 反前视自检能在"全样本"上跑出非零翻转（若恒为 0 说明检验没有失败能力）
    #    构造：前 60 天涨停 40 家（清淡）、后 60 天 100 家（尾部骤热）。
    #    第 60 天时滚动窗内全是 40 → p75=40、当日 40 记为"高潮"；而全样本 p75 已被后半段
    #    抬到 100 → 同一天记为"复苏"。这一天就是翻转日——证明该检验**有失败能力**。
    from app.services.regime_service import DailyMarketStat

    stats = [DailyMarketStat(trade_date=f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}",
                             limit_up=(40 if i < 60 else 100), adv=2000, dec=1000)
             for i in range(120)]
    chk = full_sample_flip_check(stats, domain="自检构造样本（前 60 日清淡 40 家／后 60 日骤热 100 家）")
    assert chk["n"] > 0, "自检样本应产出可比对天数"
    assert chk["n_flip"] > 0, "构造样本下全样本/滚动必然翻转，为 0 说明检验恒等（无失败能力）"
    # F13：域三件必须齐 —— 域随样本变，率不带域就是把「6.9 倍」的坑留给读者
    assert chk["domain"]["n"] == chk["n"], "域里的 n 必须与顶层 n 同源"
    assert chk["rate_label"] and chk["rate_label"].startswith("@[域="), "率必须带域标签"
    print("SELFTEST OK", {"roll_vs_full_flip": chk["n_flip"], "n": chk["n"]},
          chk["rate_label"], "| conflict:", profile_direction_conflict())


if __name__ == "__main__":
    selftest()
