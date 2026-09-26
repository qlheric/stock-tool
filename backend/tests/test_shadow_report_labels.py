"""S3（`20260926-1230` 派单 §一.2）：报告通道的率必须带域标签。

红点（派单判据 1 的 S3 落点）：把 `scripts/shadow_report._cell(kind='rate')` 改回
裸值（`_fmt_pct(value)`），`test_rate_cell_carries_domain_label` 必须**红在**
`assert cell.endswith('@[域=测试组|定义=构造 6 笔|n=6]')` 上。

本测试**不读生产库**（全部为函数内构造输入），故可在任何环境跑。
"""
from __future__ import annotations

import re

import pytest

from app.services.rate_label import RateLabelError, format_rate, label_only


def _rows():
    """构造 6 笔（3 赢 3 亏），`ret` 已含成本 —— 与报告里 `_group_metrics` 的入参同形。"""
    return [{"date": "2024-05-%02d" % (i + 1), "ret": r} for i, r in
            enumerate([3.0, 2.0, 1.0, -1.5, -2.0, -2.5])]


def test_group_metrics_carries_domain():
    """`_group_metrics` 必须随组返回域三件（域名 / 怎么切 / n）。"""
    from scripts.shadow_report import _group_metrics

    m = _group_metrics(_rows(), domain="测试组", how="构造 6 笔")
    assert m["n_ret"] == 6
    assert m["domain"]["name"] == "测试组"
    assert m["domain"]["how"] == "构造 6 笔"
    assert m["domain"]["n"] == 6, "域里的 n 必须与组内可算笔数同源"


def test_rate_cell_carries_domain_label():
    """率的出口必须自带域标签；形态复用 `1957`（`%@[域=…|定义=…|n=…]`）。"""
    from scripts.shadow_report import _cell, _group_metrics

    m = _group_metrics(_rows(), domain="测试组", how="构造 6 笔")
    cell = _cell(m["win_rate"], m, kind="rate")
    assert cell.endswith("@[域=测试组|定义=构造 6 笔|n=6]"), cell
    assert re.fullmatch(r"\d+(?:\.\d+)?%@\[域=.+?\|定义=.+?\|n=\d+\]", cell), cell
    # 数值不变量：标签前的数与同一个值直接格式化的结果一致（只加标签，不改数）
    assert cell.startswith("%.2f" % m["win_rate"]), cell


def test_ratio_cell_uses_same_template_not_second_one():
    """盈亏比是**倍数不是率** ⇒ 走同一模板的 `label_only`：不造第二套，也不冒充百分数。"""
    from scripts.shadow_report import _cell, _group_metrics

    m = _group_metrics(_rows(), domain="测试组", how="构造 6 笔")
    cell = _cell(m["payoff"], m, kind="ratio")
    assert "%" not in cell, f"倍数不得带百分号：{cell!r}"
    assert cell.endswith("@[域=测试组|定义=构造 6 笔|n=6]"), cell


def test_zero_sample_does_not_print_rate():
    """新制③：n=0 须说明、**不得印率**（改前会印 `0.0` 这种假率）。"""
    from scripts.shadow_report import _cell, _group_metrics

    m = _group_metrics([], domain="空组", how="无样本")
    assert m["n_ret"] == 0
    cell = _cell(m["win_rate"], m, kind="rate")
    assert "n=0" in cell and not cell.startswith("0"), cell


def test_rate_label_outlet_rejects_bare_rate():
    """唯一出口：三件不齐即 raise（结构上印不出裸率）。"""
    for bad in (dict(value_pct=1.0, domain="", how="x", n=1),
                dict(value_pct=1.0, domain="d", how="", n=1),
                dict(value_pct=1.0, domain="d", how="x", n=0),
                dict(value_pct=None, domain="d", how="x", n=1)):
        with pytest.raises(RateLabelError):
            format_rate(**bad)
    # `label_only` 与 `format_rate` 同模板（去掉值前缀 `%` 与值），不是第二套形态
    lab = label_only(domain="d", how="h", n=3)
    assert lab == "@[域=d|定义=h|n=3]"
    assert format_rate(1.0, domain="d", how="h", n=3) == "1.00%" + lab
    # `how` 里含 `%` 时不得被 `lstrip('%')` 吃掉（只去模板那个前导 `%`）
    lab2 = label_only(domain="d", how="涨跌幅>3%时", n=3)
    assert lab2 == "@[域=d|定义=涨跌幅>3%时|n=3]", lab2
