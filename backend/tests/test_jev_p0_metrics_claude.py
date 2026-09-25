"""Jev P0 校准度量单测（Claude 独立复核补 · 派单 20260923-0800 第 ③ 项）。

被测对象 = DSH 的 `scripts/dsh_jev_p0_run.py` 里的 `ece()` / `brier()` / `auc()`。
**按文件路径直接加载真实现**（不复制一份到测试里）⇒ DSH 日后改了实现，这些用例会跟着跑、
该红就红。度量模块此前**没有任何单测**（原设计 §3 S2 就要求「+单元测试（带阳性对照）」）。

为什么必须有**阳性对照**（派单 §2③ 立的纪律）：
  只测「正常输入不炸」是假通过 —— 一个恒返回 0 的 `ece()` 也能过。
  ⇒ 必须喂两个**已知答案的极端分布**：
     ① 完美校准分布 → ECE 必须 ≈ 0；
     ② 系统性高估分布 → ECE 必须大（本例 0.40）。

口径依据（2026-09-23 复核时逐条对过 DSH 实现）：
  - 分桶 `lo <= v < hi`，最后一桶额外吃 `v == 1.0`（否则恰好 1.0 的预测会被丢掉）；
  - 空桶 `continue` ⇒ 不参与加权（等价于该桶权重 0），分母恒为**全样本 n**；
  - AUC = U / (n_pos × n_neg)，U 里平局记 0.5（Mann-Whitney 标准口径）；
  - 常数预测的 Brier 恒等于 `base × (1 - base)`（`brier([base]*n, y) == base*(1-base)`）。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

# ---------------------------------------------------------------- 加载真实现
_RUN_PY = Path(__file__).resolve().parents[1] / "scripts" / "dsh_jev_p0_run.py"
_spec = importlib.util.spec_from_file_location("dsh_jev_p0_run", _RUN_PY)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

ece = _mod.ece
brier = _mod.brier
auc = _mod.auc

_DATA = Path(__file__).resolve().parents[2] / "data"


# ================================================================ ① ece 阳性对照
def test_ece_阳性对照_完美校准分布应为0():
    """每个桶的「平均预测」恰等于「实际命中率」⇒ ECE 必须 ≈ 0。"""
    p = [0.1] * 10 + [0.9] * 10
    # 每个桶实际命中率 = 桶内平均预测：0.1 桶 10 中 1，0.9 桶 10 中 9
    y = [1] + [0] * 9 + [1] * 9 + [0]
    e, rows = ece(p, y)
    assert e == pytest.approx(0.0, abs=1e-12)
    assert len(rows) == 2  # 只有两个非空桶
    assert rows[0]["conf"] == pytest.approx(0.1, abs=1e-9)
    assert rows[0]["acc"] == pytest.approx(0.1, abs=1e-9)


def test_ece_阳性对照_系统性高估应得大ece():
    """预测恒 0.9、实际命中率只有 0.5 ⇒ ECE 必须 = |0.5-0.9| = 0.4（不许接近 0）。"""
    e, _ = ece([0.9] * 20, [1] * 10 + [0] * 10)
    assert e == pytest.approx(0.40, abs=1e-9)


def test_ece_阳性对照_低估方向对称():
    """反方向对照：预测恒 0.1、实际 0.5 ⇒ ECE 也必须 = 0.4（防实现取绝对值出错）。"""
    e, _ = ece([0.1] * 20, [1] * 10 + [0] * 10)
    assert e == pytest.approx(0.40, abs=1e-9)


# ================================================================ ② ece 分桶边界
def test_ece_边界_恰好1点0必须落在最后一桶():
    """`v == 1.0` 落在 0.9-1.0 桶；若实现漏掉，该样本会被静默丢弃。"""
    e, rows = ece([1.0], [1])
    assert len(rows) == 1, "恰好 1.0 的预测被丢掉了"
    assert rows[0]["bin"] == "0.9-1.0"
    assert e == pytest.approx(0.0, abs=1e-12)


def test_ece_边界_恰好0点0落在第一桶():
    _, rows = ece([0.0], [0])
    assert len(rows) == 1
    assert rows[0]["bin"] == "0.0-0.1"


def test_ece_边界_桶上界为开区间():
    """`lo <= v < hi`：0.5 属于 0.5-0.6，不属于 0.4-0.5。"""
    _, rows = ece([0.5], [1])
    assert rows[0]["bin"] == "0.5-0.6"


def test_ece_空桶被跳过且分母仍为全样本():
    """只有一个非空桶时，ECE = |conf-acc|（权重 n/n=1），返回曲线只有 1 行。"""
    e, rows = ece([0.05] * 4, [1, 1, 0, 0])
    assert len(rows) == 1, "空桶不应出现在可靠性曲线里"
    assert e == pytest.approx(0.45, abs=1e-9)  # |0.05 - 0.5|


def test_ece_按样本量加权():
    """ECE 是「桶占比 × 桶内偏差」的加权和，不是桶的简单平均。"""
    # 10 个命中 + 90 个未命中，全部落 0.5 桶 → conf .5 / acc .1
    e, _ = ece([0.5] * 100, [1] * 10 + [0] * 90)
    assert e == pytest.approx(0.40, abs=1e-9)


def test_ece_空输入返回None():
    e, rows = ece([], [])
    assert e is None and rows == []


# ================================================================ ③ auc
def test_auc_完美区分与完全反转():
    assert auc([0.9, 0.8, 0.2, 0.1], [1, 1, 0, 0]) == pytest.approx(1.0)
    assert auc([0.1, 0.2, 0.8, 0.9], [1, 1, 0, 0]) == pytest.approx(0.0)


def test_auc_平局按0点5():
    """平局记 0.5：正负样本预测全相同 ⇒ AUC 恒 = 0.5。"""
    assert auc([0.5, 0.5], [1, 0]) == pytest.approx(0.5)
    assert auc([0.5] * 4, [1, 1, 0, 0]) == pytest.approx(0.5)


def test_auc_平局与胜负混合():
    # pos=[0.9, 0.5] neg=[0.5, 0.1] → 对：0.9>0.5 ✓、0.9>0.1 ✓、0.5==0.5 记半分、0.5>0.1 ✓
    # U = 1 + 1 + 0.5 + 1 = 3.5，分母 2×2=4 ⇒ 0.875
    assert auc([0.9, 0.5, 0.5, 0.1], [1, 1, 0, 0]) == pytest.approx(0.875)


def test_auc_分母是npos乘nneg而不是n或npos平方():
    """3 正 2 负且正样本预测全高 ⇒ AUC 必须是 1.0。
    若实现误用 `U/n`（=0.6）或 `U/n_pos²`（=0.75）本断言即失败。"""
    assert auc([0.9, 0.8, 0.7, 0.3, 0.2], [1, 1, 1, 0, 0]) == pytest.approx(1.0)


def test_auc_与秩和公式一致含平局():
    """用「平均秩」独立实现做交叉验算（含大量平局，覆盖 0.5 分支）。"""
    p = [0.5, 0.5, 0.4, 0.9, 0.9, 0.1, 0.5, 0.7, 0.7, 0.2, 0.5, 0.9]
    y = [1, 0, 1, 0, 1, 0, 1, 1, 0, 0, 0, 1]
    assert auc(p, y) == pytest.approx(_auc_by_rank(p, y), abs=1e-12)


def test_auc_单类样本返回None():
    assert auc([0.1, 0.9], [1, 1]) is None
    assert auc([0.1, 0.9], [0, 0]) is None


def _auc_by_rank(p, y) -> float:
    """独立参考实现：AUC = (正样本秩和 - n_pos(n_pos+1)/2) / (n_pos × n_neg)，平局取平均秩。"""
    n_pos = sum(y)
    n_neg = len(y) - n_pos
    order = sorted(range(len(p)), key=lambda i: p[i])
    ranks = [0.0] * len(p)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and p[order[j + 1]] == p[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    s = sum(ranks[i] for i in range(len(p)) if y[i] == 1)
    return (s - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


# ================================================================ ④ brier
def test_brier_常数预测恒等于base乘1减base():
    """结果件写的「基线A（常数）= base×(1-base)」必须成立 —— 这是 0.2429 的来源。"""
    y = [1] * 187 + [0] * 263
    base = sum(y) / len(y)
    assert brier([base] * len(y), y) == pytest.approx(base * (1 - base), abs=1e-12)
    assert base == pytest.approx(0.41556, abs=1e-5)
    assert base * (1 - base) == pytest.approx(0.2429, abs=5e-5)


def test_brier_完美预测为0且数值正确():
    assert brier([1.0, 0.0, 1.0], [1, 0, 1]) == pytest.approx(0.0)
    assert brier([0.6, 0.4], [1, 0]) == pytest.approx((0.16 + 0.16) / 2)


# ================================================================ ⑤ 产物端到端核对
@pytest.mark.skipif(
    not (_DATA / "jev_p0_answers.jsonl").exists()
    or not (_DATA / "jev_p0_cases.jsonl").exists(),
    reason="P0 产物不在（data/jev_p0_*.jsonl），跳过端到端核对",
)
def test_与结果件头条数字一致():
    """把度量跑在真实产物上，钉死结果件 §1 的头条数字（防静默漂移）。

    这些数同时被 Claude 独立复算过（2026-09-23 复核报告 §1）。
    """
    ans = [json.loads(l) for l in (_DATA / "jev_p0_answers.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    cases = [json.loads(l) for l in (_DATA / "jev_p0_cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    assert len(ans) == 450 and len(cases) == 450

    # ---- 真值三个数 ----
    assert sum(c["truth"]["q1_limit_up"] for c in cases) == 150
    assert sum(c["truth"]["q2_one_word"] for c in cases) == 50
    assert sum(c["truth"]["q3_pos3"] for c in cases) == 187

    # ---- 度量 ----
    expect = {
        "q1_limit_up": ("p_q1", 0.0207, 0.0005, 1.0),
        "q2_one_word": ("p_q2", 0.0163, 0.0003, 1.0),
        "q3_pos3": ("p_q3", 0.0442, 0.2461, 0.4850),
    }
    for truth_key, (pf, want_ece, want_brier, want_auc) in expect.items():
        rows = [(r[pf], 1 if r["truth"][truth_key] else 0) for r in ans if r.get(pf) is not None]
        p = [x[0] for x in rows]
        y = [x[1] for x in rows]
        e, _ = ece(p, y)
        assert e == pytest.approx(want_ece, abs=5e-5), truth_key
        assert brier(p, y) == pytest.approx(want_brier, abs=5e-5), truth_key
        assert auc(p, y) == pytest.approx(want_auc, abs=5e-5), truth_key

    # ---- Q3 基础率与常数基线（结果件写 0.416 / 0.2429）----
    y3 = [1 if r["truth"]["q3_pos3"] else 0 for r in ans]
    base = sum(y3) / len(y3)
    assert base == pytest.approx(0.416, abs=5e-4)
    assert base * (1 - base) == pytest.approx(0.2429, abs=5e-5)
