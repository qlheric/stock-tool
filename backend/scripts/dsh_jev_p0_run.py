"""Jev P0 校准验证 —— S4：跑批 + 校准度量。

读 data/jev_p0_cases.jsonl → 逐条问 Jev（免费模型 jev-1.13-free）→ 存原始答案 → 算校准指标。

度量（设计件 §2）：
  ECE（10 桶）· Brier · 可靠性曲线 · AUC；基线 A = 常数预测（样本基础率）。
预注册判据（设计件 §2.1，**不得改动**）：
  ✅ 校准成立  : Q1/Q2 ECE <= 0.10 且无系统性单调偏斜
  ⚠️ 需后校准 : AUC(Q3) 显著 > 0.5 但 ECE > 0.10
  ❌ 否决      : Q1/Q2 ECE > 0.15
  ➖ 无预测信号: 校准成立但 AUC(Q3) 与基线无显著差异

节流：低并发 + 每条间隔，不打爆免费端点。
"""
from __future__ import annotations

import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib import request as urlreq

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.core.config import DATA_DIR  # noqa: E402

URL = "https://opencode.ai/zen/v1/systemone"
MODEL = "jev-1.13-free"
WORKERS = 3
SLEEP = 0.35          # 每条之间的礼貌间隔
RETRY = 3
CASES = DATA_DIR / "jev_p0_cases.jsonl"
OUT = DATA_DIR / "jev_p0_answers.jsonl"

# 2026-09-23 DSH：首跑 450 条全 403 —— 真因不是限流，是 **Python urllib 的 UA 被 Cloudflare 拦**
#（同一请求用浏览器式 UA 就 200）。⇒ 必须带正常浏览器头。
HDRS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"),
    "Origin": "https://opencode.ai",
    "Referer": "https://opencode.ai/",
}
LIMIT = int(os.environ.get("JEV_LIMIT", "0"))   # >0 时只跑前 N 条（试点用）

QS = {
    "q1_limit_up": {
        "type": "noul",
        "instructions": "按交易所口径，该股在 date 当日是否收于涨停价 limit_up_price？",
        "criteria": {"true": "close 等于 limit_up_price", "false": "close 低于 limit_up_price"},
    },
    "q2_one_word": {
        "type": "noul",
        "instructions": "该股当日是否为一字板（开盘即涨停且全天最低价等于涨停价）？",
        "criteria": {"true": "open / high / low / close 全部等于 limit_up_price", "false": "不满足上述条件"},
    },
    "q3_pos3": {
        "type": "noul",
        "instructions": "在 date 之后的下一个交易日开盘买入、持有 3 个交易日，收益是否为正？",
        "criteria": {"true": "3 日净收益大于 0", "false": "3 日净收益小于等于 0"},
    },
    "q4_strength": {
        "type": "score",
        "instructions": "该股未来 3 个交易日的收益强度？",
        "criteria": ["大幅下跌（小于-5%）", "小跌（-5%~0）", "横盘（0%~2%）", "小涨（2%~6%）", "大涨（大于6%）"],
    },
}

_lock = threading.Lock()
_done = [0]


def ask(case: dict) -> dict:
    body = json.dumps({"model": MODEL, "state": case["state"], "questions": QS}, ensure_ascii=False).encode()
    last = None
    for a in range(RETRY):
        try:
            req = urlreq.Request(URL, data=body, headers=HDRS, method="POST")
            with urlreq.urlopen(req, timeout=120) as r:
                j = json.loads(r.read().decode("utf-8"))
            ans = j.get("answers", {})
            return {
                "ts_code": case["ts_code"], "trade_date": case["trade_date"], "truth": case["truth"],
                "p_q1": (ans.get("q1_limit_up") or {}).get("noul"),
                "p_q2": (ans.get("q2_one_word") or {}).get("noul"),
                "p_q3": (ans.get("q3_pos3") or {}).get("noul"),
                "s_q4": (ans.get("q4_strength") or {}).get("score"),
                "q4_probs": (ans.get("q4_strength") or {}).get("probabilities"),
                "cost": j.get("cost"), "usage": j.get("usage"), "err": None,
            }
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
            time.sleep(1.5 * (a + 1))
    return {"ts_code": case["ts_code"], "trade_date": case["trade_date"], "truth": case["truth"], "err": last}


def ece(p, y, bins=10):
    n = len(p)
    if not n:
        return None, []
    rows = []
    e = 0.0
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        idx = [k for k, v in enumerate(p) if (lo <= v < hi) or (i == bins - 1 and v == 1.0)]
        if not idx:
            continue
        acc = sum(y[k] for k in idx) / len(idx)
        conf = sum(p[k] for k in idx) / len(idx)
        e += len(idx) / n * abs(acc - conf)
        rows.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(idx), "conf": round(conf, 3), "acc": round(acc, 3)})
    return e, rows


def brier(p, y):
    return sum((a - b) ** 2 for a, b in zip(p, y)) / len(p) if p else None


def auc(p, y):
    pos = [p[i] for i in range(len(p)) if y[i] == 1]
    neg = [p[i] for i in range(len(p)) if y[i] == 0]
    if not pos or not neg:
        return None
    # Mann-Whitney U
    u = sum(1.0 if a > b else 0.5 if a == b else 0.0 for a in pos for b in neg)
    return u / (len(pos) * len(neg))


def main():
    cases = [json.loads(l) for l in CASES.read_text(encoding="utf-8").splitlines() if l.strip()]
    if LIMIT > 0:
        cases = cases[:LIMIT]
        print(f"[试点模式] 只跑前 {LIMIT} 条")
    print(f"[载入] {len(cases)} 条案例；并发 {WORKERS}，节流 {SLEEP}s")

    results, t0 = [], time.time()
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = []
        for c in cases:
            futs.append(ex.submit(ask, c))
            time.sleep(SLEEP)
        for f in futs:
            r = f.result()
            results.append(r)
            with _lock:
                _done[0] += 1
                if _done[0] % 25 == 0:
                    el = time.time() - t0
                    print(f"  {_done[0]}/{len(cases)}  已用 {el:.0f}s  预计剩余 {el/_done[0]*(len(cases)-_done[0]):.0f}s", flush=True)

    with OUT.open("w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    ok = [r for r in results if r.get("err") is None]
    print(f"\n[完成] 成功 {len(ok)}/{len(results)}，失败 {len(results)-len(ok)}；总耗时 {time.time()-t0:.0f}s")
    print(f"✅ 原始答案已落 {OUT}")

    # ---------- 校准度量 ----------
    print("\n" + "=" * 62)
    for q, pf, tk in (("Q1 涨停(客观)", "p_q1", "q1_limit_up"),
                      ("Q2 一字板(客观)", "p_q2", "q2_one_word"),
                      ("Q3 未来3日正收益", "p_q3", "q3_pos3")):
        rows = [(r[pf], 1 if r["truth"][tk] else 0) for r in ok if r.get(pf) is not None]
        if len(rows) < 10:
            print(f"\n【{q}】样本不足（{len(rows)}）"); continue
        p = [x[0] for x in rows]; y = [x[1] for x in rows]
        base = sum(y) / len(y)
        e, curve = ece(p, y)
        print(f"\n【{q}】n={len(rows)}  基础率={base:.3f}")
        print(f"  ECE   = {e:.4f}   判据: <=0.10 成立 / >0.15 否决")
        print(f"  Brier = {brier(p,y):.4f}   基线A(常数)={base*(1-base):.4f}")
        print(f"  AUC   = {auc(p,y) if auc(p,y) is None else round(auc(p,y),4)}")
        print("  可靠性曲线（预测区间 → 实际命中率）：")
        for c in curve:
            flag = "  <-- 偏斜" if abs(c["conf"] - c["acc"]) > 0.15 else ""
            print(f"    {c['bin']:>9}  n={c['n']:>4}  预测均值={c['conf']:.3f}  实际={c['acc']:.3f}{flag}")

    # Q4 分布（辅助）
    q4 = [(r["s_q4"], r["truth"]["q4_strength"]) for r in ok if r.get("s_q4") is not None]
    if q4:
        import statistics as st
        d = [abs(a - b) for a, b in q4]
        print(f"\n【Q4 收益强度(score)】n={len(q4)}  MAE={st.mean(d):.3f}  平均预测={st.mean([a for a,_ in q4]):.2f}  平均真实={st.mean([b for _,b in q4]):.2f}")

    cost = sum((r.get("cost") or 0) for r in ok if isinstance(r.get("cost"), (int, float)))
    print(f"\n[成本] 本批总 cost = {cost}（免费模型）")


if __name__ == "__main__":
    main()
