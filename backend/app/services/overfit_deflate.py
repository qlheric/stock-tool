# -*- coding: utf-8 -*-
"""过拟合折减：Deflated Sharpe Ratio（DSR）—— E3 口径 v2「四件套」的第四件。

## 为什么要有这个模块
`knowledge/decisions/2026-09-26-e3-caliber-redefinition.md`（老大 2026-09-26 已拍 v2）要求达标须报四件套：
**有效独立样本 n ／ 试验次数 N ／ 样本外指标 ／ `PBO 或 DSR` 折减后指标**。
而 `03-Knowledge/2026-09-26-回测过拟合规范学习与E3口径v2草案-dsh.md:20` 自曝：
「每轮进化都在参数空间里搜 ⇒ 我们**从不报 N、也从不折减** —— 这是口径的第一个洞」。
本模块补这一件：**用 DSR 对"选择偏差 + 非正态性"做折减**（PBO 需组合对称 CV，另议）。

## 公式（出处：Bailey & López de Prado 2014, *The Deflated Sharpe Ratio*）
```
SR0 = sqrt(Var(SR_trials)) * ( (1-γ)·Φ⁻¹(1 - 1/N) + γ·Φ⁻¹(1 - 1/(N·e)) )      # N 次试验下的期望最大 SR
DSR = Φ( (SR - SR0) · sqrt(T-1) / sqrt(1 - γ3·SR + ((γ4-1)/4)·SR²) )
     其中 γ3 = 偏度、γ4 = 峰度（**峰度用非超额**，正态=3）
     γ = Euler–Mascheroni ≈ 0.5772156649
⇒ **DSR ≤ 0.5 视为"折减后不达标"**（约定，见规范件 §二「可决策档」：要求 PBO ≤ 0.5 或 DSR 折减后仍达标）
```
## 口径声明（禁只给数字 —— AGENTS.md 要求"计数必须写口径"）
- `sr_trials` 给了 ⇒ `Var(SR_trials)` 由**实际试验**估计 ✓（`sr_var_source="trials"`）
- 没给 ⇒ 退回 `Var ≈ 1/T`（即"单次 SR 的抽样方差"这一常用近似）并**标出来** ✓（`sr_var_source="fallback_1_over_T"`）
  ⇒ 调用方**必须**把这个来源一并报出 ✓，不许只报 DSR ✓

自检：`python -m app.services.overfit_deflate`（绿屏 + **两处必红**：N=1 不该折减；N 增大必须让 DSR 变小 ✓）
"""
from __future__ import annotations

import math

EULER_GAMMA = 0.5772156649015329


def _phi(x: float) -> float:
    """标准正态 CDF（用 erf，不引入 scipy）。"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _phi_inv(p: float) -> float:
    """标准正态分位（Acklam 近似，精度约 1e-9，够本用途）。"""
    if p <= 0.0:
        return float("-inf")
    if p >= 1.0:
        return float("inf")
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00)
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def expected_max_sharpe(n_trials: int, sr_variance: float) -> float:
    """N 次独立试验下**期望最大的 Sharpe**（`SR0`）。N≤1 或方差≤0 ⇒ 0（不折减）。"""
    if n_trials is None or n_trials <= 1 or not sr_variance or sr_variance <= 0:
        return 0.0
    n = float(n_trials)
    return math.sqrt(sr_variance) * (
        (1.0 - EULER_GAMMA) * _phi_inv(1.0 - 1.0 / n)
        + EULER_GAMMA * _phi_inv(1.0 - 1.0 / (n * math.e))
    )


def deflated_sharpe(
    sr: float,
    n_trials: int,
    n_obs: int,
    *,
    skew: float = 0.0,
    kurtosis: float = 3.0,
    sr_variance: float | None = None,
    sr_trials: list | None = None,
) -> dict:
    """返回 DSR 及其**口径**。`sr`/`sr0` 均按**同频率**（非年化）传入。

    :param n_obs: 样本长度 `T`（**有效独立样本数**，不是行数 —— 见 E3 v2 §二.2 ✓）
    :param kurtosis: **非超额**峰度（正态 = 3）
    """
    if n_obs is None or n_obs < 2:
        return {"dsr": None, "reason": "n_obs<2（样本不足，算不出）", "caliber": "insufficient"}
    if sr_trials and len([x for x in sr_trials if x is not None]) >= 2:
        xs = [float(x) for x in sr_trials if x is not None]
        mu = sum(xs) / len(xs)
        var = sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)
        src = "trials"
    elif sr_variance and sr_variance > 0:
        var = float(sr_variance)
        src = "given"
    else:
        var = 1.0 / float(n_obs)
        src = "fallback_1_over_T"
    sr0 = expected_max_sharpe(int(n_trials or 1), var)
    denom_inner = 1.0 - float(skew) * float(sr) + ((float(kurtosis) - 1.0) / 4.0) * float(sr) ** 2
    if denom_inner <= 0:
        return {"dsr": None, "reason": "分母非正（偏度/峰度过大）", "caliber": src, "sr0": sr0}
    z = (float(sr) - sr0) * math.sqrt(n_obs - 1) / math.sqrt(denom_inner)
    return {
        "dsr": _phi(z),
        "sr": float(sr),
        "sr0": sr0,
        "n_trials": int(n_trials or 1),
        "n_obs": int(n_obs),
        "skew": float(skew),
        "kurtosis": float(kurtosis),
        "sr_var": var,
        "sr_var_source": src,
        "passes": bool(_phi(z) > 0.5),   # 约定：DSR > 0.5 视为"折减后仍达标"
        "caliber": ("DSR = Φ((SR-SR0)·sqrt(T-1)/sqrt(1-γ3·SR+((γ4-1)/4)·SR²))；"
                    "SR0 = sqrt(Var(SR_trials))·((1-γ)Φ⁻¹(1-1/N)+γΦ⁻¹(1-1/(Ne)))，γ=0.5772；"
                    "峰度用非超额（正态=3）；DSR>0.5 判达标；Var(SR) 来源见 sr_var_source"),
    }


def selftest() -> int:
    """绿屏 + **两处必红**。只绿不红 = 判据无效。"""
    ok = True
    # 绿屏：N=1（没试多少次）⇒ SR0=0 ⇒ 折减后应与原 SR 同号且不低
    r1 = deflated_sharpe(sr=1.0, n_trials=1, n_obs=250)
    g1 = r1["sr0"] == 0.0 and r1["dsr"] is not None and r1["dsr"] > 0.5
    print("   [%s] 绿屏 N=1 ⇒ SR0=0、DSR=%.4f（应 >0.5，不该被折减掉）"
          % ("PASS" if g1 else "FAIL", r1["dsr"] or 0))
    ok &= g1

    # 红屏①：N 大了必须更严（SR0 上升 ⇒ DSR 下降）
    # ⚠️ 2026-10-11 修：原先用 SR=1.0 测 —— 而 SR0≈0.1~0.2 ⇒ Φ(z) **饱和到 1.0000** ⇒ 判据失去分辨力 ✗
    #   （教训：**判据的输入必须落在"结果还没饱和"的区间**，否则它测不出差异）
    #   取 SR=0.15、T=250：N=10 ⇒ SR0≈0.0996（DSR 未饱和）｜N=1000 ⇒ SR0≈0.2059（DSR 应转负）
    a = deflated_sharpe(sr=0.15, n_trials=10, n_obs=250)
    b = deflated_sharpe(sr=0.15, n_trials=1000, n_obs=250)
    g2 = (a["dsr"] is not None and b["dsr"] is not None and b["sr0"] > a["sr0"] and b["dsr"] < a["dsr"]
          and 0.0 < a["dsr"] < 1.0)
    print("   [%s] 红屏① SR=0.15、T=250：N=10⇒SR0=%.4f DSR=%.4f ｜ N=1000⇒SR0=%.4f DSR=%.4f（N 大必须更严）"
          % ("PASS" if g2 else "FAIL", a["sr0"], a["dsr"], b["sr0"], b["dsr"]))
    ok &= g2

    # 红屏②：样本短必须更严（同样 SR、N 下 T 小 ⇒ DSR 小）
    c = deflated_sharpe(sr=0.15, n_trials=100, n_obs=60)
    d = deflated_sharpe(sr=0.15, n_trials=100, n_obs=600)
    g3 = (c["dsr"] is not None and d["dsr"] is not None and c["dsr"] < d["dsr"] and d["dsr"] < 1.0)
    print("   [%s] 红屏② SR=0.15、N=100：T=60⇒DSR=%.4f ｜ T=600⇒DSR=%.4f（样本短必须更严）"
          % ("PASS" if g3 else "FAIL", c["dsr"], d["dsr"]))
    ok &= g3

    # 口径自曝：没给 sr_trials 时必须标 fallback
    e = deflated_sharpe(sr=1.0, n_trials=50, n_obs=250)
    g4 = e.get("sr_var_source") == "fallback_1_over_T"
    print("   [%s] 口径：未给 sr_trials ⇒ sr_var_source=%s（必须标出来）"
          % ("PASS" if g4 else "FAIL", e.get("sr_var_source")))
    ok &= g4

    print("SELFTEST %s" % ("OK（绿 1 / 红 2 均符合预期）" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(selftest())
