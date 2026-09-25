# -*- coding: utf-8 -*-
"""因子显著性准入闸门（"先数据后权重"制度化，DSH 派单 20260909-1550 任务②）。

判定口径（DSH 派单原文）：
  每因子每窗口给 PASS/FAIL —— |t|≥2 且 p<0.05 且方向跨窗口稳定（1/3/5 日同向）才 PASS；
  输出准入表（因子 × 窗口 × 判定 × 方向）。

后续任何因子（财务/量价/技术）进权重前，强制调用 admission_check(ic_summaries_by_horizon)。
纯函数，不碰网络与数据库：输入为各窗口 IC 汇总 dict（ic_summary 的输出），输出准入表 dict。
"""
from __future__ import annotations

# 显著性阈值（DSH 派单口径；后续回放校准改这里即可，勿散落硬编码）
T_ABS_THRESHOLD = 2.0
P_THRESHOLD = 0.05


def _judge_horizon(summary: dict) -> dict:
    """单窗口判定：|t|≥2 且 p<0.05 才 PASS；方向 = IC 均值符号（+ / - / 0 / None）。"""
    t = summary.get("t")
    p = summary.get("p")
    mean = summary.get("mean")
    ok = t is not None and p is not None and abs(t) >= T_ABS_THRESHOLD and p < P_THRESHOLD
    if mean is None:
        direction = None
    elif mean > 0:
        direction = "+"
    elif mean < 0:
        direction = "-"
    else:
        direction = "0"
    return {"verdict": "PASS" if ok else "FAIL", "direction": direction, "t": t, "p": p, "mean": mean}


def admission_check(ic_summaries_by_horizon: dict) -> dict:
    """显著性准入判定：输入 {h: ic_summary(...)}，输出准入表 dict。

    返回结构：
      horizons: {h: {verdict, direction, t, p, mean}} —— 每窗口逐项判定；
      verdict:  整体 "PASS"/"FAIL"。PASS 需同时满足 ①每窗口 |t|≥2 且 p<0.05
                ②各窗口 IC 均值同号（1/3/5 日同向）；
      direction: 整体方向（各窗口一致符号；不一致/无数据为 None）；
      reasons:  FAIL 时的原因列表（缺 t/p、|t|不足、p 不达标、方向不一致、无数据）。

    缺 t/p 字段或值为 None 视为该窗口 FAIL（兜底，不抛异常）。
    """
    if not ic_summaries_by_horizon:
        return {"horizons": {}, "verdict": "FAIL", "direction": None, "reasons": ["无任何窗口 IC 汇总数据"]}

    horizons = {h: _judge_horizon(s) for h, s in ic_summaries_by_horizon.items()}
    reasons: list[str] = []

    # ①每窗口显著性
    for h in sorted(horizons):
        j = horizons[h]
        if j["t"] is None or j["p"] is None:
            reasons.append(f"{h}日缺 t/p 统计量")
        elif abs(j["t"]) < T_ABS_THRESHOLD:
            reasons.append(f"{h}日 |t|={abs(j['t']):.2f} < {T_ABS_THRESHOLD}")
        elif j["p"] >= P_THRESHOLD:
            reasons.append(f"{h}日 p={j['p']:.4f} >= {P_THRESHOLD}")

    # ②方向跨窗口同向（仅统计有明确 + / - 方向的窗口）
    dirs = [j["direction"] for j in horizons.values() if j["direction"] in ("+", "-")]
    same_dir = len(dirs) == len(horizons) and len(set(dirs)) == 1
    if not same_dir:
        seq = [horizons[h]["direction"] for h in sorted(horizons)]
        reasons.append(f"方向跨窗口不一致：{seq}")

    verdict = "PASS" if not reasons else "FAIL"
    direction = dirs[0] if same_dir else None
    return {"horizons": horizons, "verdict": verdict, "direction": direction, "reasons": reasons}
