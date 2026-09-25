# -*- coding: utf-8 -*-
"""显著性准入闸门纯函数单元测试（E2 因子续单 任务②）。

只测 admission_check 判定逻辑，不碰网络与数据库（防烧配额）；风格对齐 test_financial_factor.py。
"""
from app.services.factor_admission import admission_check


def _summary(t=None, p=None, mean=0.05):
    """构造一个形如 ic_summary 输出的汇总 dict（n/std/ir 与判定无关）。"""
    return {"n": 20, "mean": mean, "std": 0.1, "ir": 0.5, "t": t, "p": p}


def test_pass_when_all_windows_significant_and_same_direction():
    s = {
        1: _summary(t=2.5, p=0.01, mean=0.05),
        3: _summary(t=3.0, p=0.005, mean=0.04),
        5: _summary(t=2.1, p=0.04, mean=0.03),
    }
    r = admission_check(s)
    assert r["verdict"] == "PASS"
    assert r["direction"] == "+"
    assert all(r["horizons"][h]["verdict"] == "PASS" for h in (1, 3, 5))


def test_negative_direction_consistent_pass():
    # 负向因子（如 grossprofit_margin 短线负向）三窗口一致负向也应 PASS
    s = {
        1: _summary(t=-2.5, p=0.01, mean=-0.05),
        3: _summary(t=-3.0, p=0.005, mean=-0.04),
        5: _summary(t=-2.1, p=0.04, mean=-0.03),
    }
    r = admission_check(s)
    assert r["verdict"] == "PASS"
    assert r["direction"] == "-"


def test_fail_when_direction_mixed():
    s = {
        1: _summary(t=2.5, p=0.01, mean=0.05),
        3: _summary(t=3.0, p=0.005, mean=-0.04),  # 3 日反向
        5: _summary(t=2.1, p=0.04, mean=0.03),
    }
    r = admission_check(s)
    assert r["verdict"] == "FAIL"
    assert r["direction"] is None
    assert any("方向" in x for x in r["reasons"])


def test_fail_when_t_below_threshold():
    s = {
        1: _summary(t=1.5, p=0.01, mean=0.05),  # |t|<2
        3: _summary(t=3.0, p=0.005, mean=0.05),
        5: _summary(t=2.5, p=0.01, mean=0.05),
    }
    r = admission_check(s)
    assert r["verdict"] == "FAIL"
    assert r["horizons"][1]["verdict"] == "FAIL"
    assert r["horizons"][3]["verdict"] == "PASS"  # 其余窗口正常


def test_fail_when_p_above_threshold():
    s = {
        1: _summary(t=2.5, p=0.06, mean=0.05),  # p>=0.05
        3: _summary(t=3.0, p=0.005, mean=0.05),
        5: _summary(t=2.5, p=0.01, mean=0.05),
    }
    r = admission_check(s)
    assert r["verdict"] == "FAIL"
    assert r["horizons"][1]["verdict"] == "FAIL"


def test_fail_when_missing_t_p_fields():
    # 缺 t/p 字段（老数据/异常汇总）兜底 FAIL，不抛异常
    s = {
        1: {"n": 20, "mean": 0.05},  # 无 t/p 键
        3: _summary(t=3.0, p=0.005, mean=0.05),
        5: _summary(t=2.5, p=0.01, mean=0.05),
    }
    r = admission_check(s)
    assert r["verdict"] == "FAIL"
    assert r["horizons"][1]["verdict"] == "FAIL"
    assert any("缺 t/p" in x for x in r["reasons"])


def test_fail_when_t_p_none():
    s = {
        1: _summary(t=None, p=None, mean=None),
        3: _summary(t=3.0, p=0.005, mean=0.05),
        5: _summary(t=2.5, p=0.01, mean=0.05),
    }
    r = admission_check(s)
    assert r["verdict"] == "FAIL"
    assert r["horizons"][1]["direction"] is None


def test_fail_when_empty_input():
    r = admission_check({})
    assert r["verdict"] == "FAIL"
    assert r["horizons"] == {}
