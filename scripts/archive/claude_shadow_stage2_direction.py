"""影子通道 阶 2：把「动态因子组合」作为 `hybrid` 的**方向输入**接进来（只做影子，不接生产）。

派单：`20260925-0046` 的母单 `00-Inbox/Dispatch-Queue/20260924-1100-dsh-claude-factor-combo-hybrid-stage2.md`
（DSH `2026-09-25 00:45:37` 裁定「§一 三项前置已清 ⇒ 立即开阶 2」）。

纪律（照抄派单 §二 + §五，逐条在代码里落成硬约束）：

  1. **走阶 1 的 `app/quant/adapters/` 契约**：`market_source.load_bundle` 出捆包、
     `signal_source.signals_from_evolution` 出信号、`result_sink.to_validation_payload` 落结果。
     `app/services/` 与 `app/api/` **零改动**（回执里贴 `git diff --stat`）。
  2. **影子期只让「方向输入」这一个轴变**：三条臂（低量能 / 反转 / 动态组合）**共用同一个
     `KlineBundle` 与同一个 `HybridConfig` 对象** ⇒ 净值差只能归因到方向输入。
  3. **`stop_pct` 钳死**：写死为 `PINNED_STOP_PCT`，三臂同一个值；越界即 RAISE；
     明令禁止 `0.08`（正号 ⇒ 止损永不触发）与 `0.0`（⇒ 每日无理由清仓），也禁 `≤ -1`。
     🔴 钳死值**不是止损裁定** —— 它只是「把这一轴钉住」，产物里必须显式标注。
  4. **`gate="off"`**（裁定 §四.4 选 (c)）：闸门是第三个正交轴，影子期不动它。
     机械判据：`n_gate_skip` 必须 = `0`（若 ≠ 0 ⇒ 「gate 真是 off」被证伪）。
  5. **方向输入一律 `pct_chg` 累乘口径**（`direction_filter.compute_ret20` 的同口径），
     **禁用** `close/close[i-20]-1`（除权会被算成暴跌 —— 母单前置② 的裁定）。
     本脚本**自带口径互证**：抽样若干 (票, 日)，用 `compute_ret20` 独立复算并与
     因子列比对，差值必须落在浮点容差内（读数写进产物）。
  6. **不改** `FACTORS` / IC 阈值 / 滚动窗 / `fwd5` 语义；**不动** `direction_filter` 已有实现。

只读生产库（SQLAlchemy `mode=ro` URI）；产物写 `00-Inbox/Drafts/`，**不写生产树、不 commit**。

用法（**必须** cwd=backend）：
    cd G:\\workagent1\\stock-tool\\backend
    .\\.venv\\Scripts\\python.exe -X utf8 scripts\\claude_shadow_stage2_direction.py
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from pathlib import Path
from types import SimpleNamespace

# ---- 直跑（不经包管理）时把 backend 根与 scripts 目录塞进 sys.path ----
_BACKEND = Path(__file__).resolve().parents[1]
_SCRIPTS = Path(__file__).resolve().parent
for _p in (str(_BACKEND), str(_SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# stderr 口径（门 `2026-09-20-r290-systemexit-stderr-scan-claude.py`）：本件有**字符串形态**
# `SystemExit(f"窗口 … 内无 K 线 …")` / `SystemExit("三臂无共同可用调仓日 …")` ⇒ 拒绝消息必走
# stderr，裸调下按本机 CP936 写出 ⇒ 乱码。（pytest 捕获流 `CaptureIO`/`EncodedFile` 亦是
# `io.TextIOWrapper` 子类，`reconfigure` 可用 —— 本件被 `tests/test_shadow_stage2_direction.py` import。）
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import dsh_quant_direction_scan as scan  # noqa: E402  # 因子/IC/选股参考实现，**不重写**
from app.models.kline import KlineDaily  # noqa: E402
from app.quant.adapters.market_source import load_bundle  # noqa: E402
from app.quant.adapters.result_sink import to_validation_payload  # noqa: E402
from app.quant.adapters.signal_source import signals_from_evolution  # noqa: E402
from app.quant.hybrid import HybridConfig, run_hybrid  # noqa: E402
from app.services.direction_filter import compute_ret20  # noqa: E402

# ============================== 参数区（跑前写死） ==============================

DB_RO = "sqlite:///file:G:/workagent1/stock-tool/data/stock_tool.db?mode=ro&uri=true"

START = "2025-06-01"          # 数据窗口下界（给足滚动 IC / 60 日均量所必需的历史）
END = "2026-09-24"            # 数据窗口上界（= 库内 kline_daily 最大日期）
REBAL = 5                     # 调仓节奏：每 5 个交易日一期（与 dsh_quant_direction_scan.REBAL 同口径）
TOPN = 20                     # 每期选股票数（与 scan.TOPN 同口径）
IC_WINDOW = 12                # 滚动 IC 窗（与 scan.factor_ic_series 默认同口径）
IC_TOPN = 3                   # 动态组合每期取 |IC| 最大的 3 个因子（= factor_combo_service 口径）

# 🔴 影子期**钳死**的止损档（派单 §五 硬约束）：写死在此，三臂共用，越界即 RAISE。
PINNED_STOP_PCT = -0.05
GATE = "off"                  # 裁定 §四.4 选 (c)：影子期闸门关

FORBIDDEN_STOP_PCT = (0.08, 0.0)   # 两个「不抛异常、只表现为行为异常」的陷阱值

OUTDIR = Path(r"G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts")

ARMS = ("lowturn", "reversal", "combo")
ARM_DESC = {
    "lowturn": "低量能（= 生产现状方向，turn_proxy 低值端）",
    "reversal": "反转（ret20 低值端，pct_chg 累乘口径）",
    "combo": "动态因子组合（滚动 IC top-3 定向合成）= 本单要接的方向输入",
}

FACTORS = ["ret20", "turn_proxy", "vol20", "amt_rel"]   # = factor_combo_service.py:25 FACTORS
HIST_MIN = 120                # = scan 里 `hist_days >= 120` 的门（跟它一致，否则选股面不等价）


# ============================== 契约守卫（无 DB 依赖，可单测） ==============================


def resolve_pinned_stop(value) -> float:
    """钳死值契约：**越界即 RAISE**（派单 §二.2 / §五）。

    拦两类「不抛异常、只表现为行为异常」的陷阱值（`app/quant/hybrid.py:40` 同族）：
      · 正号（如 `0.08`）⇒ 止损线 = 成本×(1+0.08) ⇒ **永不触发**（静默失效）；
      · `0.0`          ⇒ 止损线 = 成本价        ⇒ **每日无理由清仓**；
      · `≤ -1`         ⇒ 数学上越界；
      · `-0.99`        ⇒ 等价于「把止损关掉」，**不得进影子基线**（母单前置② 的原始事故）。
    另：**必须等于本脚本写死的 `PINNED_STOP_PCT`** —— 三臂不许各自带值。
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"stop_pct 必须是数字（收到 {type(value).__name__}: {value!r}）")
    v = float(value)
    if v in FORBIDDEN_STOP_PCT:
        raise ValueError(
            f"stop_pct={v!r} 是明令禁止值：正号 ⇒ 止损永不触发；0.0 ⇒ 每日无理由清仓"
        )
    if not (-1.0 < v < 0.0):
        raise ValueError(f"stop_pct={v!r} 越界：必须满足 -1 < stop_pct < 0（-0.99 ≈ 关掉止损）")
    if v != PINNED_STOP_PCT:
        raise ValueError(
            f"stop_pct={v!r} ≠ 写死的钳死值 {PINNED_STOP_PCT!r} —— 三臂必须共用同一值"
        )
    return v


def signals_for_arm(arm: str, picks: dict[str, list[str]], scores: dict[str, dict[str, float]]):
    """`{date: [code]}` + `{date: {code: score}}` → `{date: [Signal]}`（**走阶 1 适配层**）。

    `score → value` 的映射**只此一处实现**（`signal_source.score_to_value`，`v1.8.54②` 复写判据）：
    本函数把每期的选股结果包成「带 `ts_code` / `score` / `strategy_type` 属性」的轻行对象，
    直接喂给 `signals_from_evolution` —— 从而**原样复用**生产侧的「按 score 去重 → 期内百分位 →
    构造 `Signal`（A 股无个股做空，方向恒 LONG）」语义，**不另写一份**。

    ⚠ 口径选择（**登记为待 DSH 复核**）：`signals_from_evolution` 的 docstring 面向
    「生产选股记录」，本处喂的是因子选股结果。两者的**契约面一致**（属性行 + score），
    但这一「复用是否越界」由 DSH 裁。
    """
    out = {}
    for d, codes in picks.items():
        rows = [SimpleNamespace(ts_code=c, symbol=c, strategy_type=arm,
                                score=float(scores[d][c])) for c in codes]
        out[d] = signals_from_evolution(rows, d)
    return out


def run_arms(bundle, signals_by_arm: dict, cfg: HybridConfig, rebal_dates: list[str],
             runner=run_hybrid) -> dict:
    """三臂共用**同一个** `bundle` 与**同一个** `cfg` 对象 ⇒ 差异只能归因到方向输入。

    `runner` 可注入（单测用假 runner 断言「同对象」这件事本身，见 tests）。
    """
    out = {}
    for arm in ARMS:
        sigs = signals_by_arm.get(arm)
        if sigs is None:
            raise KeyError(f"缺臂 {arm}: 三臂必须齐全，否则对照不成立")
        out[arm] = runner(
            bundle.dates, sigs, bundle.close_map, bundle.preclose_map,
            bundle.open_map, bundle.low_map, bundle.env_map, rebal_dates,
            cfg=cfg, is_st_map=bundle.is_st_map,
        )
    return out


# ============================== 数据侧 ==============================


def _ro_engine():
    """生产库只读引擎（`mode=ro`，任何写入都会被 SQLite 拒绝）。"""
    return create_engine(DB_RO, future=True)


def _env_map(days: list[str]) -> tuple[dict[str, str], dict]:
    """环境四态来源：**生产** `regime_service.get_market_state()`（只调只读查询，不改它）。

    ⚠ 权威源归属仍是 r380 §8 请示 1 的待裁项（另一套 = 离线 `scan.load_env`）。
    本脚本**显式记录用了哪一套**；且本单 `gate="off"` ⇒ 环境**不参与开合**，
    `n_gate_skip` 必须为 0（这是「gate 真是 off」的机械判据，不是口头声明）。
    """
    from app.services.regime_service import get_market_state
    out: dict[str, str] = {}
    detail: dict[str, dict] = {}
    for d in days:
        r = get_market_state(d)
        st = r.get("state")
        detail[d] = {"state": st, "trade_date": r.get("trade_date")}
        if st:
            out[d] = st
    return out, detail


def arm_scores(k, rebal_dates: list[str]) -> dict[str, dict[str, dict[str, float]]]:
    """三条臂在每期的**打分**（越高 = 越该买）。

    与 `scan.pick_by_factor` / `scan.dynamic_factor_combo` **同式**：复用 `scan._z`（不重写），
    并**逐字沿用它们同一个快照口径** —— 列清单**含 `fwd5`**、`hist_days >= 120`、
    `dropna` 后 ≥ 200 只。打分只是给 `signal_source` 一个「期内百分位」的输入；
    **选股集合以 scan 的函数为准**，两者一致性由 `crosscheck_picks()` 逐期机械核对。

    🔴 快照列里为什么必须有 `fwd5`（本轮实测踩到、已收口）：`fwd5` 是**前视量**，
    仅 IC 计算需要，但它进了 `dropna` ⇒ **快照池取决于前视列是否齐**：
    实测 `2026-08-24` 池 `4966`（无 fwd5）vs `4959`（带 fwd5），top20 集合差 `4` 只；
    且**数据集末尾 5 个交易日**（`shift(-5)` 恒 NaN）整日池为 `0` ⇒ `scan` 那侧**产不出选股**。
    ⇒ 本脚本**照抄 scan 口径**（否则「三臂同源」这句话不成立），并把
    「尾部 5 个交易日无选股面」作为**显式缺口**登记进产物与回执，**不悄悄补**。
    """
    # 与 scan 的三个快照函数**逐字同列**（含 fwd5）；改这里 = 改口径，必须同步复核 crosscheck。
    POOL = {"lowturn": ["ts_code", "turn_proxy", "fwd5"],
            "reversal": ["ts_code", "ret20", "fwd5"]}
    ics = scan.factor_ic_series(k, rebal_dates, FACTORS, window=IC_WINDOW)
    out: dict[str, dict[str, dict[str, float]]] = {a: {} for a in ARMS}
    for d in rebal_dates:
        # ---- lowturn：turn_proxy 低值端 ----
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= HIST_MIN)][POOL["lowturn"]].dropna()
        if len(snap) >= 200:
            z = scan._z(-snap["turn_proxy"])
            out["lowturn"][d] = dict(zip(snap["ts_code"], z))
        # ---- reversal：ret20 低值端 ----
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= HIST_MIN)][POOL["reversal"]].dropna()
        if len(snap) >= 200:
            z = scan._z(-snap["ret20"])
            out["reversal"][d] = dict(zip(snap["ts_code"], z))
        # ---- combo：按 |IC| 取 top-3 因子，按 IC 符号定向合成 ----
        avail = {f: ics[f][d] for f in FACTORS if d in ics[f]}
        if not avail:
            continue
        chosen = sorted(avail.items(), key=lambda kv: -abs(kv[1]))[:IC_TOPN]
        snap = k[(k["trade_date"] == d) & (k["hist_days"] >= HIST_MIN)][
            ["ts_code"] + [f for f, _ in chosen] + ["fwd5"]].dropna()
        if len(snap) < 200:
            continue
        score = sum((1 if ic >= 0 else -1) * scan._z(snap[f]) for f, ic in chosen)
        out["combo"][d] = dict(zip(snap["ts_code"], score))
    return out


def topn_picks(scores: dict[str, dict[str, float]], topn: int = TOPN) -> list[str]:
    """按打分取前 `topn` 只（并列不保证顺序，故调用方须做集合比较而非列表比较）。"""
    return sorted(scores, key=lambda c: -scores[c])[:topn]


def crosscheck_picks(scores_by_arm, scan_picks: dict[str, dict[str, list[str]]]) -> list[str]:
    """机械判据：我按打分取 topN 的集合 必须 == `scan` 现成函数的输出集合（逐期）。

    不一致 ⇒ RAISE（**不许**「差不多就行」——那正是本单要防的口径漂移）。
    """
    bad: list[str] = []
    for arm in ARMS:
        mine = {d: set(topn_picks(s)) for d, s in scores_by_arm[arm].items()}
        theirs = {d: set(v) for d, v in scan_picks[arm].items()}
        for d in sorted(set(mine) | set(theirs)):
            if mine.get(d, set()) != theirs.get(d, set()):
                bad.append(f"{arm}@{d}: 我 {len(mine.get(d, set()))} 只 vs scan {len(theirs.get(d, set()))} 只")
    if bad:
        raise AssertionError("选股集合与 scan 现成函数不一致（口径已漂移）：\n  " + "\n  ".join(bad[:10]))
    return bad


def ret20_caliber_probe(k, n_sample: int = 200, seed: int = 20260925) -> dict:
    """口径互证：抽样 (票, 日)，用 `compute_ret20`（`pct_chg` 累乘）独立复算，与因子列比对。

    🔴 这一步是**本单最容易假绿的地方**：因子列由 `dsh_quant_direction_scan.load_factors`
    的 pandas 写法算出（`cp.cumprod()`），而派单要求的方向输入口径是
    `direction_filter.compute_ret20`。两者**若不同构**，影子读数就带口径歧义。
    ⇒ 本探针把「同口径」从口头声明变成**可复算读数**。
    """
    import random

    rnd = random.Random(seed)
    codes = sorted(k["ts_code"].unique())
    hit = miss = 0
    worst = 0.0
    worst_at = ""
    checked = 0
    for _ in range(n_sample):
        code = rnd.choice(codes)
        sub = k[k["ts_code"] == code]
        if len(sub) < HIST_MIN:
            continue
        row = sub.iloc[rnd.randrange(HIST_MIN, len(sub))]
        d = row["trade_date"]
        rets = sub[sub["trade_date"] <= d]["r"].tolist()
        if len(rets) < 20:
            continue
        mine = compute_ret20(rets, window=20)
        theirs = row["ret20"]
        if mine is None or theirs is None or theirs != theirs:
            continue
        checked += 1
        diff = abs(float(mine) - float(theirs))
        if diff > worst:
            worst, worst_at = diff, f"{code}@{d}"
        if diff <= 1e-9:
            hit += 1
        else:
            miss += 1
    return {"checked": checked, "identical_1e-9": hit, "diff": miss,
            "max_abs_diff": worst, "max_abs_diff_at": worst_at,
            "note": "pandas 累乘列 vs direction_filter.compute_ret20（同一 pct_chg 序列）"}


# ============================== 主流程 ==============================


def _write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="\n", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="影子通道 阶 2：方向输入对照（只读 · 不接生产）")
    ap.add_argument("--start", default=START)
    ap.add_argument("--end", default=END)
    ap.add_argument("--tag", default="")
    args = ap.parse_args(argv)

    pinned = resolve_pinned_stop(PINNED_STOP_PCT)      # 契约守卫先跑（越界即在这里 RAISE）
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tag = args.tag or f"{args.start}_{args.end}"

    print(f"=== 影子通道 阶 2：方向输入对照 @ {tag} ===")
    print(f"🔴 止损钳死 = {pinned}（**不是止损裁定**）；gate={GATE}；topN={TOPN}；rebal={REBAL}")
    print(f"🔴 三臂 = {ARMS} ⇒ {[ARM_DESC[a] for a in ARMS]}\n")

    # ---------- 1. 因子面（只读库；复用 scan 的因子实现，不重写） ----------
    k = scan.load_factors()
    span = (k["trade_date"].min(), k["trade_date"].max())
    k = k[(k["trade_date"] >= args.start) & (k["trade_date"] <= args.end)].copy()
    if k.empty:
        raise SystemExit(f"窗口 [{args.start}, {args.end}] 内无 K 线 —— 拒绝产出空产物")
    dates = sorted(k["trade_date"].unique())
    rebal_dates = dates[::REBAL]
    print(f"[因子面] 库内 {span[0]}..{span[1]}；本窗口 {dates[0]}..{dates[-1]} "
          f"交易日 {len(dates)} / 期数 {len(rebal_dates)}")

    # ---------- 2. 口径互证（pct_chg 累乘） ----------
    probe = ret20_caliber_probe(k)
    print(f"[口径] ret20 抽样 {probe['checked']} 点：逐位一致(≤1e-9) {probe['identical_1e-9']}"
          f" / 有差 {probe['diff']} / 最大差 {probe['max_abs_diff']:.3e} @ {probe['max_abs_diff_at']}")

    # ---------- 3. 三臂选股（scan 现成函数为准）+ 打分（给信号用） ----------
    scan_picks = {
        "lowturn": scan.pick_by_factor(k, rebal_dates, "turn_proxy", high=False),
        "reversal": scan.pick_by_factor(k, rebal_dates, "ret20", high=False),
        "combo": scan.dynamic_factor_combo(k, rebal_dates, FACTORS, top_n=IC_TOPN, window=IC_WINDOW),
    }
    scores_by_arm = arm_scores(k, rebal_dates)
    crosscheck_picks(scores_by_arm, scan_picks)         # 不一致即 RAISE
    print(f"[选股] 逐期与 scan 现成函数集合一致 ✅ "
          f"（期数 lowturn {len(scan_picks['lowturn'])} / reversal {len(scan_picks['reversal'])}"
          f" / combo {len(scan_picks['combo'])}）")

    # 样本起点日 = 三臂**都有**选股的第一个调仓日（缺任何一期都会在下面显式列出）
    common = [d for d in rebal_dates
              if all(d in scan_picks[a] and scan_picks[a][d] for a in ARMS)]
    if not common:
        raise SystemExit("三臂无共同可用调仓日 —— 样本为空，拒绝产出")
    sample_start = common[0]
    aligned_rebal = [d for d in rebal_dates if d >= sample_start]
    missing_by_arm = {a: [d for d in aligned_rebal if d not in scan_picks[a] or not scan_picks[a][d]]
                      for a in ARMS}
    print(f"[样本] 起点日 {sample_start}；对齐后期数 {len(aligned_rebal)}；"
          f"单臂缺失 {[(a, len(v)) for a, v in missing_by_arm.items()]}")
    # 🔴 尾部缺口（**显式登记，不悄悄补**）：`scan` 的快照 dropna 含前视列 `fwd5`，
    #    数据集末尾 5 个交易日 `shift(-5)` 恒 NaN ⇒ 整日池为 0 ⇒ 三臂全无选股面。
    last_pick_day = max(d for a in ARMS for d in scan_picks[a])
    tail_gap = [d for d in dates if d > last_pick_day]
    print(f"[样本] 尾部无选股面交易日 {len(tail_gap)} 天（{tail_gap[:1]}..{tail_gap[-1:]}）"
          f"—— 根因=参考实现快照含前视列 fwd5，已登记不补")

    # ---------- 4. 捆包（阶 1 适配器；标的域 = 三臂选股并集，三臂**共用同一个 bundle**） ----------
    universe = sorted({c for a in ARMS for lst in scan_picks[a].values() for c in lst})
    eng = _ro_engine()
    with Session(eng) as db:
        n_win_days = len(db.execute(
            select(KlineDaily.trade_date).where(
                KlineDaily.trade_date >= args.start,
                KlineDaily.trade_date <= args.end,
            ).distinct()).all())
        print(f"[捆包] 窗口内交易日（全市场口径） {n_win_days} 天")
        env_map, env_detail = _env_map(dates)
        bundle = load_bundle(db, args.start, args.end, as_of=now,
                             env_map=env_map, ts_codes=universe)
    n_rows = sum(len(v) for v in bundle.close_map.values())
    print(f"[捆包] 标的 {len(bundle.close_map)} 只 / K 线行 {n_rows} / as_of={bundle.as_of} "
          f"/ env 覆盖 {len(env_map)}/{len(bundle.dates)}")

    # ---------- 5. 三臂跑引擎（同一 bundle、同一 cfg 对象） ----------
    cfg = HybridConfig(stop_pct=pinned, gate=GATE,
                       max_position_pct=0.10, max_gross_exposure=1.0, gross_target=1.0)
    assert cfg.stop_pct == pinned, "钳死值在进引擎前被改"
    signals_by_arm = {a: signals_for_arm(a, scan_picks[a], scores_by_arm[a]) for a in ARMS}
    for a in ARMS:
        n_sig = sum(len(v) for v in signals_by_arm[a].values())
        print(f"[信号/{a}] 期数 {len(signals_by_arm[a])} / 信号 {n_sig} 条")

    results = run_arms(bundle, signals_by_arm, cfg, aligned_rebal)
    payloads = {a: to_validation_payload(results[a], bundle) for a in ARMS}

    # ---------- 6. 判据 ----------
    hard: dict[str, tuple[bool, str]] = {}

    # H1 止损钳死（对象同一性 + 值一致）
    hard["H1"] = (cfg.stop_pct == pinned, f"cfg.stop_pct={cfg.stop_pct}（写死 {PINNED_STOP_PCT}），三臂同一 cfg 对象")

    # H2 账本恒等式（每臂）
    bad_arms = [a for a in ARMS if not payloads[a]["ledger_identity"]["ok"]]
    hard["H2"] = (not bad_arms,
                  " ; ".join(f"{a}: checked={payloads[a]['ledger_identity']['n_checked']} "
                             f"failed={payloads[a]['ledger_identity']['n_failed']}" for a in ARMS))

    # H3 gate 真是 off（机械判据：零空仓跳过）
    nskip = {a: payloads[a]["n_gate_skip"] for a in ARMS}
    hard["H3"] = (all(v == 0 for v in nskip.values()), f"n_gate_skip = {nskip}（gate=off ⇒ 必须全 0）")

    # H4 零静默降级：三臂信号表都非空（空信号表 = 「引擎照跑、什么都没买」那类最阴的失败）
    empty = [a for a in ARMS if not any(signals_by_arm[a].values())]
    hard["H4"] = (not empty, f"空信号臂 = {empty}（非空输入必须非空输出）")

    # H5 方向输入确实不同（否则「只让一个轴变」退化成「什么都没变」）
    sig_sets = {a: {d: tuple(sorted(s.ts_code for s in v)) for d, v in signals_by_arm[a].items()}
                for a in ARMS}
    diff_pairs = [f"{x}vs{y}" for i, x in enumerate(ARMS) for y in ARMS[i + 1:]
                  if sig_sets[x] != sig_sets[y]]
    hard["H5"] = (len(diff_pairs) == 3, f"三对臂互不相同 = {diff_pairs}")

    # H6 逐日可比：样本期内每个交易日都有三臂净值（equity_curve 长度 = 交易日数）
    lens = {a: len(payloads[a]["equity_curve"]) for a in ARMS}
    hard["H6"] = (all(v == len(bundle.dates) for v in lens.values()),
                  f"equity_curve 长度 {lens} vs 交易日 {len(bundle.dates)}")

    # ---------- 7. 落盘 ----------
    rows_daily: list[dict] = []
    for i, d in enumerate(bundle.dates):
        row = {"date": d, "is_rebal": int(d in set(aligned_rebal))}
        for a in ARMS:
            eq = payloads[a]["equity_curve"]
            row[f"{a}_equity"] = f"{eq[i]:.4f}" if i < len(eq) else ""
        rows_daily.append(row)
    rows_rebal = [{"date": d, "arm": a, "n_picks": len(scan_picks[a].get(d, []))}
                  for d in aligned_rebal for a in ARMS]

    m = {a: payloads[a]["metrics"] for a in ARMS}
    summary = {
        "generated_at": now,
        "dispatch": "20260924-1100-dsh-claude-factor-combo-hybrid-stage2",
        "window": [args.start, args.end],
        "sample_start": sample_start,
        "n_trading_days": len(bundle.dates),
        "n_rebal_aligned": len(aligned_rebal),
        "rebal_missing_by_arm": {a: v for a, v in missing_by_arm.items()},
        "tail_gap_dates": tail_gap,
        "tail_gap_reason": "参考实现（scan.pick_by_factor/dynamic_factor_combo）的快照 dropna 含前视列"
                           " fwd5；数据集末尾 5 个交易日 shift(-5) 恒 NaN ⇒ 整日池 = 0 ⇒ 三臂均无选股面。"
                           "本单照抄该口径以保「三臂同源」，缺口**显式登记、不悄悄补**。",
        "stop_pct_pinned": pinned,
        "stop_pct_note": "钳死值**不是止损裁定**；三臂共用同一 HybridConfig 对象",
        "gate": GATE,
        "direction_caliber": "pct_chg 累乘（compute_ret20 同口径）",
        "caliber_probe": probe,
        "env_source": "app.services.regime_service.get_market_state（生产口径；gate=off ⇒ 不参与开合）",
        "universe_n_codes": len(bundle.close_map),
        "n_kline_rows": n_rows,
        "hard_gates": {k2: {"pass": v2[0], "why": v2[1]} for k2, v2 in hard.items()},
        "metrics": m,
    }
    csv_daily = OUTDIR / f"2026-09-25-影子通道阶2-逐日对照-{tag}.csv"
    csv_rebal = OUTDIR / f"2026-09-25-影子通道阶2-调仓期明细-{tag}.csv"
    js = OUTDIR / f"2026-09-25-影子通道阶2-产物-{tag}.json"
    txt = OUTDIR / f"2026-09-25-影子通道阶2-摘要-{tag}.txt"

    _write_csv(csv_daily, rows_daily, ["date", "is_rebal"] + [f"{a}_equity" for a in ARMS])
    _write_csv(csv_rebal, rows_rebal, ["date", "arm", "n_picks"])
    js.write_text(json.dumps({**summary, "payloads": payloads}, ensure_ascii=False, indent=2),
                  encoding="utf-8")
    with open(txt, "w", newline="\n", encoding="utf-8") as f:
        f.write(f"影子通道 阶 2 摘要 · {now}\n")
        f.write(f"派单 20260924-1100（DSH 00:45:37 裁定开阶 2）\n")
        f.write(f"窗口 {args.start}..{args.end} / 样本起点日 {sample_start} / "
                f"交易日 {len(bundle.dates)} / 对齐期数 {len(aligned_rebal)}\n")
        f.write(f"🔴 止损钳死 = {pinned}（**不是止损裁定**）· gate={GATE} · "
                f"方向口径 = pct_chg 累乘\n")
        f.write(f"🔴 三臂共用同一 bundle 与同一 cfg 对象 ⇒ 差异只能归因到「方向输入」\n")
        f.write(f"⚠ 尾部无选股面交易日 {len(tail_gap)} 天 {tail_gap}（口径原因见 JSON tail_gap_reason）\n")
        if any(missing_by_arm.values()):
            f.write(f"⚠ 单臂缺失期：{[(a, v) for a, v in missing_by_arm.items() if v]}\n")
        f.write("\n")
        f.write("== 硬门 ==\n")
        for k2 in ("H1", "H2", "H3", "H4", "H5", "H6"):
            ok, why = hard[k2]
            f.write(f"  {k2} [{'PASS' if ok else 'FAIL'}] {why}\n")
        f.write("\n== 软读数（只记录，不设门 —— r380 §5 纪律）==\n")
        for a in ARMS:
            mm = m[a]
            f.write(f"  {a:<9} 累计 {mm['total_return']*100:+.2f}% / 回撤 {mm['max_drawdown']*100:.2f}%"
                    f" / 夏普 {(mm['sharpe'] or 0):.2f}\n")
        f.write(f"\n  口径互证: {probe}\n")

    print("\n产物：")
    for p in (csv_daily, csv_rebal, js, txt):
        print(f"  → {p} ({p.stat().st_size} B)")
    print("\n" + "=" * 62)
    for k2 in ("H1", "H2", "H3", "H4", "H5", "H6"):
        ok, why = hard[k2]
        print(f"{k2} [{'PASS' if ok else 'FAIL'}] {why}")
    for a in ARMS:
        mm = m[a]
        print(f"[{a:<9}] 累计 {mm['total_return']*100:+.2f}% / 回撤 {mm['max_drawdown']*100:.2f}% "
              f"/ 夏普 {(mm['sharpe'] or 0):.2f}")
    return 0 if all(v[0] for v in hard.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
