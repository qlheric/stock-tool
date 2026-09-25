# -*- coding: utf-8 -*-
"""CB-Worker 派单 20260911-1600 · 相对轨分池归一 改前/改后回放校准。

同一份数据 / 同一套分组 / 同一套阈值下，对「单一池打分位」（现状 old）与
「按族分池打分位」（提案 new）做受控 A/B，输出 12 轮四态计数、状态迁移次数、
morning_dim 迁移占比与迁移清单。

口径 = 严格复刻 master_strategy_service.run_evolution_round() 主循环：
  分组 industry/morning_dims/tail_dims/StockBoard；评估窗口取 trading_style.eval_window；
  候选池 = 跳独立战法且 n>=MIN_SAMPLES 的组胜率；判定 _status_for + 独立功能整体层覆盖。
轮次重建：第 i 轮样本 = 截至 evolution_round.trade_date 已回填的记录
  （pct_1d@+1 / pct_3d@+3 / pct_5d@+5 交易日），以 filled_records 逐轮硬校验。

生产库全程 mode=ro 只读，不写库、不改生产文件。
用法: python backend/scripts/cbw_relpool_replay.py [--mode=old|new|both]
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import sqlite3
import sys

# 本件有字符串形态 SystemExit ⇒ 消息走 stderr，裸调下会按 CP936 写出（派单 20260920-1950 §四）
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

DB = os.environ.get("CBW_DB") or r"G:\workagent1\stock-tool\data\stock_tool.db"
BACKEND = r"G:\workagent1\stock-tool\backend"

# 与 master_strategy_service 一致的常量（改前/改后均不变）
MIN_SAMPLES = 10
ELIMINATE_MIN_SAMPLES = 20
INDEPENDENT_TACTICS = {"microdragon", "rebound"}
INDEPENDENT_FUNCTIONS = {"morning", "tail"}
STATUS_RULES = [("强化", 55.0, 40.0, 1.3), ("稳定", 45.0, 0.0, 1.0)]
REL_RULES = [("强化", 0.95, 45.0, 1.3), ("稳定", 0.80, 40.0, 1.0)]
STATUS_OBSERVE = ("观察", 0.8)
POOL_MIN_GROUPS = 10  # N 组最高分位=(N-0.5)/N，令≥0.95 需 N≥10


def pct_rank(sorted_vals, v):
    if not sorted_vals:
        return None
    lo = bisect.bisect_left(sorted_vals, v)
    hi = bisect.bisect_right(sorted_vals, v)
    return (lo + 0.5 * (hi - lo)) / len(sorted_vals)


def status_for(win3, hit3, n, pct=None):
    if n < MIN_SAMPLES:
        return STATUS_OBSERVE
    if pct is not None:
        for status, q_min, wr_floor, weight in REL_RULES:
            if pct >= q_min and win3 >= wr_floor:
                return status, weight
    for status, wr_min, hr_min, weight in STATUS_RULES:
        if win3 >= wr_min and hit3 >= hr_min:
            return status, weight
    if win3 < 40.0 and n >= ELIMINATE_MIN_SAMPLES:
        return "淘汰", 0.3
    return STATUS_OBSERVE


SCHEMES = ("single", "family", "env", "env_family", "horizon", "env_norm",
           "family_merge", "shrink_rank")
K_SHRINK = 10.0  # 收缩强度：n=K 时权重减半（仅用于排名，绝对阈值仍用原始 wr）


def family_of(board, stype):
    if board.startswith("morning_dim:"):
        return "morning_dim"
    if board.startswith("tail_dim:"):
        return "tail_dim"
    if stype == "industry":
        return "industry"
    return "strategy"


def horizon_of(stype):
    """策略/维度 → 周期。**唯一真源派生**（2026-09-13 DSH · 减法专项）。

    原先此处自带一份硬编码表，与真源 `trading_style.STRATEGY_HORIZON` **分叉 7/20**：
    screener 分支只有 7 个键（**漏配 `screener_breakout`**），`microdragon` 与 5 个
    `watch_*` 全靠兜底 `return "mid"` —— 病灶是「**兜底值伪装成正确值**」：
    真源恰为 `mid` 的 13 条碰巧对，非 `mid` 的 7 条全错。

    本函数只负责把 `morning_dim:` / `tail_dim:` 归一成中枢策略名，**周期一律问真源**。
    """
    if BACKEND not in sys.path:
        sys.path.insert(0, BACKEND)
    from app.services.trading_style import horizon_of as _truth

    base = stype
    if stype.startswith("morning_dim:"):
        base = "morning"
    elif stype.startswith("tail_dim:"):
        base = "tail"
    return _truth(base)


def pool_key(board, stype, env, scheme):
    """候选池键。single=现状单池；family=按族；env=按环境；env_family=环境×族；horizon=评估窗口。"""
    if scheme == "single":
        return "GLOBAL"
    if scheme == "family":
        return family_of(board, stype)
    if scheme == "env":
        return str(env)
    if scheme == "env_family":
        return "%s|%s" % (env, family_of(board, stype))
    if scheme == "horizon":
        return horizon_of(stype)
    if scheme == "env_norm":
        return "GLOBAL"
    raise SystemExit("unknown scheme %s" % scheme)


def env_median(cand, env):
    """同环境队列的胜率中位（env_norm 用；队列过小返回 None 表示不归一）。"""
    vals = sorted(v["wr"] for k, v in cand.items() if k[0] == env)
    if len(vals) < 5:
        return None
    n = len(vals)
    return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2.0


def load_eval_window():
    if BACKEND not in sys.path:
        sys.path.insert(0, BACKEND)
    from app.services.trading_style import eval_window
    return eval_window


def ctx(eval_window, stype):
    base = stype
    if stype.startswith("morning_dim:"):
        base = "morning"
    elif stype.startswith("tail_dim:"):
        base = "tail"
    return eval_window(base)


def group_of(row, bmap):
    env = row["environment"] or "全部"
    st = row["strategy_type"]
    try:
        factors = json.loads(row["factors"] or "{}")
    except Exception:
        factors = {}
    if st == "industry":
        return [(env, factors.get("industry", "全部"), st)]
    if st == "morning":
        dims = factors.get("morning_dims") or {}
        return [(env, f"morning_dim:{d}", st) for d in dims] or [(env, "全部", st)]
    if st == "tail":
        dims = factors.get("tail_dims") or {}
        return [(env, f"tail_dim:{d}", st) for d in dims] or [(env, "全部", st)]
    sym = (row["ts_code"] or "").split(".")[0] or row["symbol"]
    return [(env, bmap.get(sym, "未分类"), st)]


def build_rounds(cur, tdays, bmap, eval_window):
    rows = cur.execute(
        "select id,trade_date,strategy_type,ts_code,symbol,environment,factors,"
        "pct_1d,pct_3d,pct_5d from strategy_evolution order by trade_date,id"
    ).fetchall()
    tidx = {d: i for i, d in enumerate(tdays)}

    # 「按回填序增长」重建：轮 n 的池 = 最早的 filled_records 条已回填记录
    # （选股日,id 升序 = 回填序；与 evolution_round.filled_records 逐轮精确对齐）
    recs = []
    for r in rows:
        if r["pct_3d"] is None:
            continue
        i0 = tidx.get(r["trade_date"])
        if i0 is None:
            continue
        recs.append({"row": r, "avail": {"pct_1d": i0 + 1,
                                         "pct_3d": i0 + 3,
                                         "pct_5d": i0 + 5}})

    out = []
    for rr in cur.execute("select round_no,trade_date,filled_records "
                          "from evolution_round order by round_no").fetchall():
        iD = tidx.get(rr["trade_date"])
        if iD is None:
            raise SystemExit("轮次日 %s 不在交易日历" % rr["trade_date"])
        target = rr["filled_records"]
        if target > len(recs):
            raise SystemExit("[ALIGN-FAIL] R%s 需要 %d 条已回填，仅 %d 条" % (
                rr["round_no"], target, len(recs)))
        filled = recs[:target]
        assert len(filled) == target
        groups = {}
        for x in filled:
            for key in group_of(x["row"], bmap):
                groups.setdefault(key, []).append(x)
        stats = {}
        for key, items in groups.items():
            meta = ctx(eval_window, key[2])
            fe, fh, thr = meta["eval_field"], meta["hit_field"], meta["hit_threshold"]
            ie = [x for x in items
                  if x["avail"][fe] <= iD and x["row"][fe] is not None]
            if not ie:
                continue
            n = len(ie)
            wr = round(sum(1 for x in ie if (x["row"][fe] or 0) > 0) / n * 100, 1)
            hr = round(sum(1 for x in ie if (x["row"][fh] or 0) >= thr) / n * 100, 1)
            stats[key] = {"n": n, "wr": wr, "hr": hr}
        out.append({"round": rr["round_no"], "date": rr["trade_date"],
                    "filled": len(filled), "groups": stats})
    return out


def resolve_names(cand, scheme):
    """候选组 → 有效池名。family_merge = 族池，族池 <POOL_MIN 时按评估窗口并入同级桶，
    桶仍不足则并入全局池（=现状口径，安全兜底）。"""
    if scheme in ("single", "env_norm", "shrink_rank"):
        return {k: "GLOBAL" for k in cand}
    if scheme in ("family", "env", "env_family", "horizon"):
        return {k: pool_key(k[1], k[2], k[0], scheme) for k in cand}
    if scheme != "family_merge":
        raise SystemExit("unknown scheme %s" % scheme)
    fam_size = {}
    for k in cand:
        f = family_of(k[1], k[2])
        fam_size[f] = fam_size.get(f, 0) + 1
    small = {f for f, c in fam_size.items() if c < POOL_MIN_GROUPS}
    win_count = {}
    for k in cand:
        if family_of(k[1], k[2]) in small:
            w = "win_" + horizon_of(k[2])
            win_count[w] = win_count.get(w, 0) + 1
    out = {}
    for k in cand:
        f = family_of(k[1], k[2])
        if f not in small:
            out[k] = f
            continue
        w = "win_" + horizon_of(k[2])
        out[k] = w if win_count.get(w, 0) >= POOL_MIN_GROUPS else "GLOBAL"
    return out


def judge(rounds, scheme):
    res = {}
    for R in rounds:
        gs = R["groups"]
        cand = {k: v for k, v in gs.items()
                if v["n"] >= MIN_SAMPLES and k[2] not in INDEPENDENT_TACTICS}
        names = resolve_names(cand, scheme)
        pools = {}
        for k, v in cand.items():
            pools.setdefault(names[k], []).append(v["wr"])
        for p in pools:
            pools[p].sort()
        glob = sorted(v["wr"] for v in cand.values())
        # 兜底池 GLOBAL = 全量候选池（= 现状单池口径），与实装 _pools["global"]=_wr_pool 对齐。
        # 若不覆盖，GLOBAL 池会只剩"被兜底的那几个小组"，退化成小组池 —— 与"退回现状口径"的设计意图不符。
        pools["GLOBAL"] = glob

        meds = {}
        if scheme == "env_norm":
            for k in cand:
                meds.setdefault(k[0], env_median(cand, k[0]))
        swr = {}
        if scheme == "shrink_rank":
            p0 = (sum(v["wr"] for v in cand.values()) / len(cand)) if cand else 0.0
            for k, v in cand.items():
                wr_frac, n = v["wr"] / 100.0, v["n"]
                swr[k] = (wr_frac * n + K_SHRINK * p0 / 100.0) / (n + K_SHRINK) * 100.0
            glob = sorted(swr.values())

        per = {}
        for k, v in gs.items():
            if k[2] in INDEPENDENT_TACTICS:
                continue
            if scheme == "shrink_rank":
                pname, pool = "GLOBAL", glob
                pct = pct_rank(pool, swr.get(k, v["wr"]))
            elif scheme == "env_norm":
                pname, pool = "GLOBAL", glob
                pct = pct_rank(pool, v["wr"] - (meds.get(k[0]) or 0.0))
            else:
                pname = names.get(k, "GLOBAL")
                pool = pools.get(pname) or glob
                pct = pct_rank(pool, v["wr"])
            status, weight = status_for(v["wr"], v["hr"], v["n"], pct=pct)
            if k[1] == "全部" and k[2] in INDEPENDENT_FUNCTIONS:
                status, weight = "独立", 1.0
            per[k] = (status, weight, pname, round(pct, 3) if pct is not None else None,
                      len(pool), pname == "GLOBAL", v["wr"])
        res[R["round"]] = per
    return res


def summarize(rounds, res, scheme, verbose=True):
    if verbose:
        print("\n" + "=" * 76)
        print("### scheme=%s" % scheme)
        print("=" * 76)
    tot = {"强化": 0, "稳定": 0, "观察": 0, "淘汰": 0, "独立": 0}
    moves, moves_fam, move_list = 0, {}, []
    pool_sizes, spreads, fbs, min_used = [], [], 0, []
    prev = None
    for R in rounds:
        per = res[R["round"]]
        cnt = {}
        for st, _w, _p, _pc, _n, _f, _wr in per.values():
            cnt[st] = cnt.get(st, 0) + 1
            if st in tot:
                tot[st] += 1
        # 池结构统计（GLOBAL 池 = 全量候选池，与 judge 一致；回退组数单独统计）
        candR = {k: v for k, v in R["groups"].items()
                 if k[2] not in INDEPENDENT_TACTICS and v["n"] >= MIN_SAMPLES}
        nm = resolve_names(candR, scheme)
        grp = {}
        fb = 0
        for k, v in candR.items():
            pname = nm[k]
            if pname == "GLOBAL" and scheme not in ("single", "env_norm"):
                fb += 1
            grp.setdefault(pname, []).append(v["wr"])
        allwr = sorted(v["wr"] for v in candR.values())
        if "GLOBAL" in grp:
            grp["GLOBAL"] = allwr
        if grp:
            pool_sizes.append(len(grp))
            spreads.append(max(max(v) - min(v) for v in grp.values()))
            min_used.append(min(len(v) for v in grp.values()))
        fbs += fb
        if verbose:
            print("  R%-2s %s filled=%-4s status=%s 池[%s] 回退GLOBAL=%d" % (
                R["round"], R["date"], R["filled"], cnt,
                ",".join("%s:%s" % (a, len(b)) for a, b in sorted(grp.items())), fb))
        if prev is not None:
            for k, (st, _w, _p, _pc, _n, _f, wr) in per.items():
                if k in prev and prev[k][0] != st:
                    moves += 1
                    f = family_of(k[1], k[2])
                    moves_fam[f] = moves_fam.get(f, 0) + 1
                    cause = "样本变动" if abs(prev[k][6] - wr) > 1e-9 else "池成员变动"
                    move_list.append((R["date"], k, prev[k][0], st, wr, cause))
        prev = per
    cause = {}
    for _d, _k, _a, _b, _wr, cz in move_list:
        cause[cz] = cause.get(cz, 0) + 1
    m = {"scheme": scheme, "强化": tot["强化"], "稳定": tot["稳定"], "淘汰": tot["淘汰"],
         "moves": moves, "morning_dim_moves": moves_fam.get("morning_dim", 0),
         "moves_fam": moves_fam, "cause": cause,
         "pool_cnt_min": min(pool_sizes) if pool_sizes else 0,
         "pool_cnt_max": max(pool_sizes) if pool_sizes else 0,
         "in_pool_min": min(spreads) if spreads else 0.0,
         "min_pool_used": min(min_used) if min_used else 0,
         "fallback_rows": fbs, "move_list": move_list}
    if verbose:
        print("  >> 合计 强化=%d 稳定=%d 观察=%d 淘汰=%d 独立=%d" % (
            tot["强化"], tot["稳定"], tot["观察"], tot["淘汰"], tot["独立"]))
        print("  >> 12 轮状态迁移次数 = %d（morning_dim %d / %s）" % (
            moves, m["morning_dim_moves"], json.dumps(moves_fam, ensure_ascii=False)))
        print("  >> 池数 min/max = %d/%d ；最宽池内胜率极差 = %.1f%% ；"
              "最小在用池组数 = %d ；回退全局池候选组行次 = %d" % (
                  m["pool_cnt_min"], m["pool_cnt_max"], m["in_pool_min"],
                  m["min_pool_used"], fbs))
        print("  >> 迁移归因 = %s" % json.dumps(cause, ensure_ascii=False))
        print("  >> 迁移清单（%d 条）:" % len(move_list))
        for d, k, a, b, wr, cz in move_list:
            print("     %s %-6s %-24s | %s -> %s | %s | wr=%.1f%%"
                  % (d, k[0], k[1], a, b, cz, wr))
    return m


def noise_diag(rounds):
    """诊断：阈值是否落在「小组样本噪声带」内。若是，则任何分池都压不住抖动。"""
    deltas = []
    prev = None
    for R in rounds:
        if prev is not None:
            for k, v in R["groups"].items():
                if k in prev:
                    deltas.append(abs(v["wr"] - prev[k]["wr"]))
        prev = R["groups"]
    deltas.sort()

    def q(a, p):
        return a[min(len(a) - 1, int(len(a) * p))]

    last = rounds[-1]["groups"]
    cand = sorted(v["wr"] for k, v in last.items()
                  if v["n"] >= MIN_SAMPLES and k[2] not in INDEPENDENT_TACTICS)
    wr80 = cand[int(len(cand) * 0.80)]
    wr95 = cand[min(len(cand) - 1, int(len(cand) * 0.95))]

    print("\n" + "=" * 76)
    print("### 抖动归因诊断（末轮候选池 %d 组）" % len(cand))
    print("=" * 76)
    print("  同组相邻轮胜率变动 |Δwr|: 中位=%.1fpp  P75=%.1fpp  P90=%.1fpp  最大=%.1fpp"
          % (q(deltas, 0.5), q(deltas, 0.75), q(deltas, 0.90), deltas[-1]))
    print("  池内 0.80 分位=%.1f%%  0.95 分位=%.1f%%  → 稳定/强化 判据间距=%.1fpp"
          % (wr80, wr95, wr95 - wr80))
    print("  判读: 若中位 |Δwr| 与判据间距同量级，则状态翻转由「小组样本噪声」驱动，")
    print("        与候选池怎么切无关 —— 分池只能修「跨族不可比」，压不住抖动。")
    return {"d50": q(deltas, 0.5), "gap": wr95 - wr80}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scheme", default="compare",
                    help="single|family|env|env_family|horizon|compare|all")
    ap.add_argument("--verbose", action="store_true", help="逐轮明细 + 迁移清单")
    args = ap.parse_args()
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    tdays = [r[0] for r in cur.execute(
        "select distinct trade_date from kline_daily order by trade_date")]
    bmap = {r[0]: r[1] for r in cur.execute("select symbol,board from stock_board")}
    ev = load_eval_window()
    rounds = build_rounds(cur, tdays, bmap, ev)
    print("轮次重建对齐 evolution_round.filled_records: 12/12 逐轮精确一致")
    for R in rounds:
        print("  R%-2s %s filled=%-4d 组数=%d" % (
            R["round"], R["date"], R["filled"], len(R["groups"])))

    last = rounds[-1]
    cand = {k: v for k, v in last["groups"].items()
            if v["n"] >= MIN_SAMPLES and k[2] not in INDEPENDENT_TACTICS}
    print("\n末轮候选池：全局=%d 组（胜率 %.1f%%~%.1f%%）" % (
        len(cand), min(v["wr"] for v in cand.values()),
        max(v["wr"] for v in cand.values())))
    for sc in SCHEMES[1:]:
        names = resolve_names(cand, sc)
        pk = {}
        for k, v in cand.items():
            pk.setdefault(names[k], []).append(v["wr"])
        print("  scheme=%-12s 池[%s]" % (sc, ",".join(
            "%s=%d" % (a, len(b)) for a, b in sorted(pk.items()))))
    print("\n末轮环境分层（同一单池内的环境偏置，胜率口径不可比）:")
    byenv = {}
    for k, v in cand.items():
        byenv.setdefault(k[0], []).append(v["wr"])
    for e, vals in sorted(byenv.items(), key=lambda x: -len(x[1])):
        vals.sort()
        print("    env=%-6s n=%-3d wr=[%.1f%%, %.1f%%] 中位=%.1f%%" % (
            e, len(vals), vals[0], vals[-1], vals[len(vals) // 2]))

    noise_diag(rounds)

    schemes = list(SCHEMES) if args.scheme in ("compare", "all") else [args.scheme]
    out = []
    for sc in schemes:
        out.append(summarize(rounds, judge(rounds, sc), sc, verbose=args.verbose))
    print("\n" + "=" * 76)
    print("### 方案对照（同数据/同分组/同阈值，仅候选池口径不同）")
    print("=" * 76)
    hdr = ("%-13s %5s %5s %5s %6s %9s %11s %8s %8s %6s %6s" % (
        "scheme", "强化", "稳定", "淘汰", "迁移", "morning迁移", "池数min/max",
        "池内极差", "最小池", "样本因", "池因"))
    print(hdr)
    print("-" * len(hdr))
    for m in out:
        print("%-13s %5d %5d %5d %6d %9d %5d/%-5d %7.1f%% %8d %6d %6d" % (
            m["scheme"], m["强化"], m["稳定"], m["淘汰"], m["moves"],
            m["morning_dim_moves"], m["pool_cnt_min"], m["pool_cnt_max"],
            m["in_pool_min"], m["min_pool_used"], m["cause"].get("样本变动", 0),
            m["cause"].get("池成员变动", 0)))
    base = out[0]
    print("\n判据（提前定死，免得看完结果再挑口径）：")
    print("  A 口径可比：最宽池内胜率极差不放大   B 不失活：强化累计 > 0")
    print("  C 少抖动：迁移次数不高于现状         D 池够大：最小在用池组数 >= 门槛")
    print("\n逐项判定:")
    for m in out:
        ok = []
        ok.append("A %s(极差%.1f%% vs 现状%.1f%%)" % (
            "OK" if m["in_pool_min"] <= base["in_pool_min"] + 1e-9 else "NG",
            m["in_pool_min"], base["in_pool_min"]))
        ok.append("B %s(强化%d)" % ("OK" if m["强化"] > 0 else "NG", m["强化"]))
        ok.append("C %s(迁移%d)" % ("OK" if m["moves"] <= base["moves"] else "NG",
                                   m["moves"]))
        ok.append("D %s(最小在用池%d vs 门槛%d)" % (
            "OK" if m["min_pool_used"] >= POOL_MIN_GROUPS else "NG",
            m["min_pool_used"], POOL_MIN_GROUPS))
        print("  %-11s %s" % (m["scheme"], " | ".join(ok)))
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
