"""秒级预警「覆盖面可审计」回归（派单 `20260924-1100-dsh-claude-alert-coverage-auditable`）。

病根（DSH `2026-09-24 10:5x` 盘中亲验）：心跳**只有汇总** ⇒
`triggered=0` 有**两种同形的含义** —— 「真的都没跌破」与「又静默失效了」，
**从日志上完全分不出来**。本文件把两类判据钉住：

  · **明细必须逐只摊开**（含无价的票，不许静默消失）；
  · **`⚠已跌破未触发` 是哨兵**：当前实现下 `dist < 0 ⟺ 进 hits`（同一次循环、同一条式子）
    ⇒ **恒不亮**；它的价值是「将来有人改坏 `hits` 判据时当场亮出来」。
    故本文件**必须双向对照**：阳性面（该亮时亮）＋ 阴性面（不该亮时不亮），
    **只证阳性面的门不算证过** —— 少一个阴性面，一个恒亮的错误标记也能全绿。

纯函数测试：不连数据库、不发网络（判据落在 `_detail_lines` / `_source_lines` 上）。
"""
from __future__ import annotations

from app.services.realtime_alert_service import MAX_DETAIL, _detail_lines, _source_lines


def _mk_detail(code: str, price, stop, dist, name="测试股") -> dict:
    return {"ts_code": code, "name": name, "price": price, "stop": stop,
            "dist_pct": dist, "no_quote": price is None}


def _mk_out(details, hits=(), covered=None, expected=None, sources=None) -> dict:
    return {"detail": details, "hits": list(hits),
            "covered": len(details) if covered is None else covered,
            "expected": len(details) if expected is None else expected,
            "sources": sources if sources is not None else {}}


def test_明细逐只给出价与距离():
    """核心交付：每只票都要有「现价 / 止损 / 距止损」三段（可审计的最小粒度）。"""
    out = _mk_out([_mk_detail("600519.SH", 1235.99, 1180.00, 4.7458)])
    text = "\n".join(_detail_lines(out))
    assert "600519.SH" in text
    assert "现价 1235.99" in text
    assert "止损 1180.00" in text
    assert "距止损 +4.75%" in text
    assert "最贴近止损的一只：600519.SH 距 +4.75%" in text


def test_已跌破却未进hits必须亮哨兵_阳性面():
    """**阳性面**：距离为负 + 不在 `hits` ⇒ 必须出现 `⚠已跌破未触发`（真 bug 的形状）。"""
    out = _mk_out([_mk_detail("000001.SZ", 10.0, 11.0, -9.09)], hits=[])
    assert "⚠已跌破未触发" in "\n".join(_detail_lines(out))


def test_已跌破且已进hits不亮哨兵_阴性面():
    """**阴性面**：同一条明细进了 `hits` ⇒ **不许**亮哨兵。

    这一条是本文件的存在理由：删掉 `hits` 判定（改成只看 `dist<0`），
    上一条仍会绿 —— **只有这一条会红**。
    """
    d = _mk_detail("000001.SZ", 10.0, 11.0, -9.09)
    out = _mk_out([d], hits=[{"ts_code": "000001.SZ"}])
    assert "⚠已跌破未触发" not in "\n".join(_detail_lines(out))


def test_无价票不得静默消失():
    """缺价的票要显式列成「无实时行情（未覆盖）」—— 省略它 = 静默少一只。"""
    out = _mk_out([_mk_detail("000002.SZ", None, 12.0, None)])
    text = "\n".join(_detail_lines(out))
    assert "000002.SZ" in text and "无实时行情（未覆盖）" in text
    assert "最贴近止损的一只" not in text  # 全无价 ⇒ 不编「最贴近」


def test_明细超过上限要截断并报余数():
    """行数受控：超 `MAX_DETAIL` 只 ⇒ 截断 + 显式报「余 N 只」（不静默丢）。"""
    many = [_mk_detail(f"{i:06d}.SZ", 10.0, 9.0, 11.11) for i in range(MAX_DETAIL + 2)]
    text = "\n".join(_detail_lines(_mk_out(many)))
    assert text.count("现价 10.00") == MAX_DETAIL
    assert f"…余 2 只" in text


def test_缺detail字段倾向报坏():
    """缺字段不打「0 只」冒充正常 —— 报「缺失」让人看见（与心跳 `failed` 默认 1 同取向）。"""
    assert "缺失" in "\n".join(_detail_lines({"detail": None}))


def test_止损为空时距离不编数():
    """`stop=0` ⇒ 距离无量纲意义 ⇒ 报 `—`，**不编 0.00%**（守「未知必须是未知」）。"""
    text = "\n".join(_detail_lines(_mk_out([_mk_detail("000003.SZ", 10.0, 0, None)])))
    assert "距止损 —" in text


def test_来源行按来源计数():
    """`expected` 自己也要可审计：报出这 5 只分别从哪个来源进来。"""
    out = _mk_out([], sources={"600519.SH": "今日候选", "000858.SZ": "今日候选",
                               "300750.SZ": "真实持仓"})
    text = "\n".join(_source_lines(out))
    assert "期望来源（3 只）" in text
    assert "今日候选x2" in text and "真实持仓x1" in text


def test_缺sources字段倾向报坏():
    assert "缺失" in "\n".join(_source_lines({"sources": None}))
