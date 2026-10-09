# -*- coding: utf-8 -*-
"""symbol_to_ts_code 的前缀映射单测（2026-10-09 DSH 修 ETF 错标后补）。

事故背景：原实现只认 60/68/90 与 00/30/20，**ETF/基金全部掉进 else 被默认成北交所**
⇒ `159100 → 159100.BJ`、`510050 → 510050.BJ` ⇒ 同一个 6 位码在库里出现 `.BJ` 与正确后缀
**两行**，同一只票被算两次（2026-10-08 两融 `.BJ 578` 全为错标）。
"""
import pytest

from app.utils.stock_code import symbol_to_ts_code


@pytest.mark.parametrize("symbol,expected", [
    # 沪市
    ("600519", "600519.SH"), ("601398", "601398.SH"), ("603259", "603259.SH"),
    ("688185", "688185.SH"), ("689009", "689009.SH"),
    ("900901", "900901.SH"),          # 沪市 B 股
    ("510050", "510050.SH"), ("510300", "510300.SH"),
    ("512880", "512880.SH"), ("515000", "515000.SH"),
    ("560000", "560000.SH"), ("588000", "588000.SH"), ("520800", "520800.SH"),
    ("113050", "113050.SH"),          # 沪市可转债
    # 深市
    ("000001", "000001.SZ"), ("002415", "002415.SZ"), ("300750", "300750.SZ"),
    ("301190", "301190.SZ"),
    ("200011", "200011.SZ"),          # 深市 B 股
    ("159100", "159100.SZ"), ("159915", "159915.SZ"),
    ("160632", "160632.SZ"), ("180101", "180101.SZ"),
    ("128145", "128145.SZ"),          # 深市可转债
    # 北交所
    ("430047", "430047.BJ"), ("830799", "830799.BJ"), ("870204", "870204.BJ"),
    ("920001", "920001.BJ"),
])
def test_prefix_mapping(symbol, expected):
    assert symbol_to_ts_code(symbol) == expected


def test_etf_prefixes_are_not_beijing():
    """回归钉死：ETF/基金**不得**再被判成北交所（事故的直接形状）。"""
    for s in ("159100", "510050", "512880", "560000", "588000", "520800",
              "159915", "160632", "180101", "510300", "515000"):
        assert not symbol_to_ts_code(s).endswith(".BJ"), s


def test_legacy_prefixes_unchanged():
    """向后兼容：老实现覆盖的段，映射必须**一字不变**（库内主表只有这些段）。"""
    group_sh = ("600519", "601398", "688185", "900901")
    group_sz = ("000001", "002415", "300750", "200011")
    for s in group_sh:
        assert symbol_to_ts_code(s).endswith(".SH")
    for s in group_sz:
        assert symbol_to_ts_code(s).endswith(".SZ")


def test_short_symbol_is_zero_padded():
    assert symbol_to_ts_code("1") == "000001.SZ"
    assert symbol_to_ts_code(" 600519 ") == "600519.SH"


def test_unknown_prefix_is_visible_not_silent(caplog):
    """未知前缀：仍按北交所兜底（兼容），但**必须留下一行 WARNING**（不静默）。"""
    with caplog.at_level("WARNING"):
        got = symbol_to_ts_code("999999")
    assert got == "999999.BJ"
    msgs = [r.getMessage() for r in caplog.records]
    assert any("未知前缀" in m for m in msgs), "未知前缀必须留痕，实测日志：%s" % msgs
