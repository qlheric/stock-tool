# -*- coding: utf-8 -*-
"""真实交易成本模型（单一口径实现，供所有回测脚本 import）。

背景（派单 20261002-2105 / 六门审判 门4红）：
    现役回测脚本用 `COST = 0.002`（固定双向 0.2%）、且**不含最低佣金 5 元**
    => 10 万资金 / 50 只（每只 2000 元）下，真实单次全换成本 = 0.752%，旧口径低估约 2.5 倍。

真实档四要素：
    佣金   万2.5（0.025%），**单笔最低 5 元**（按单笔成交额判定，双向）
    印花税 万5（0.05%），**仅卖出单边**
    过户费 万0.1（0.001%），双向
    滑点   0.1%，双向（成交价不利偏移，计入成本）

可复算锚点（本单要求逐条复现，见 --selftest）：
    single_pct  = 0.752%   (capital=100000, position_count=50, turnover=1.0 单次全换)
    year_pct_wk = 39.1%    (周频 52 期/年：0.752% * 52  = 39.104%)
    year_pct_mo = 9.02%    (月频 12 期/年：0.752% * 12  = 9.024%)

自检：`python scripts/cost_model.py`（等价 --selftest），逐条断言上述读数。
"""
import sys

# ── 真实档费率常量（单一真相源，改这里即全仓库生效）──
COMMISSION_RATE = 0.00025     # 佣金 万2.5，双向
MIN_COMMISSION = 5.0          # 单笔最低佣金（元/笔），按单笔成交额判定
STAMP_TAX_RATE = 0.0005       # 印花税 万5，仅卖出
TRANSFER_RATE = 0.00001       # 过户费 万0.1，双向
SLIPPAGE_RATE = 0.001         # 滑点 0.1%，双向

# ── 旧口径（保留对照，勿用于新结论）──
LEGACY_COST = 0.002           # 固定双向 0.2%，不含最低佣金


def side_cost(amount, side):
    """单边（买 / 卖）成本。

    amount: 该笔成交额（元）
    side:   'buy' 或 'sell'
    返回:   {'fee': 扣费额(元), 'pct': 占成交额比例(小数), 'breakdown': {...}}
    """
    if side not in ('buy', 'sell'):
        raise ValueError("side must be 'buy' or 'sell', got %r" % (side,))
    comm = max(amount * COMMISSION_RATE, MIN_COMMISSION)   # 佣金，命中 5 元下限
    transfer = amount * TRANSFER_RATE                      # 过户费，双向
    stamp = amount * STAMP_TAX_RATE if side == 'sell' else 0.0   # 印花税，仅卖出
    slip = amount * SLIPPAGE_RATE                          # 滑点，双向
    fee = comm + transfer + stamp + slip
    pct = fee / amount if amount else 0.0
    return {'fee': fee, 'pct': pct,
            'breakdown': {'commission': comm, 'stamp_tax': stamp,
                          'transfer': transfer, 'slippage': slip}}


def round_trip_cost(amount):
    """单只往返（买 + 卖）成本。返回 {'fee': 元, 'pct': 占单只金额比例(小数)}。"""
    b = side_cost(amount, 'buy')
    s = side_cost(amount, 'sell')
    fee = b['fee'] + s['fee']
    return {'fee': fee, 'pct': (fee / amount if amount else 0.0),
            'buy': b, 'sell': s}


def turnover_cost_pct(capital, position_count, turnover=1.0):
    """一次调仓的成本占**组合净值**比例（小数）。

    capital:        组合资金（元）
    position_count: 持仓只数（等权，每只 capital / position_count）
    turnover:       本次被换掉的仓位比例（1.0 = 全换）
    """
    per_pos = capital / position_count
    rt = round_trip_cost(per_pos)
    # 被换掉的等效只数 = position_count * turnover，逐只按往返成本扣
    return rt['fee'] * position_count * turnover / capital


def annual_cost_pct(capital, position_count, periods_per_year, turnover=1.0):
    """年化成本占组合净值比例（小数）。

    periods_per_year: 周频 52 / 月频 12 / 季频 4。
    """
    return turnover_cost_pct(capital, position_count, turnover) * periods_per_year


def cost_for_model(model, capital, position_count, turnover=1.0):
    """按口径名返回**单笔往返成本占单只金额比例**（小数）—— 回测脚本直接当 `cost=` 用。

    model='legacy' => 固定 0.002（旧口径，对照用）
    model='real'   => 真实档（turnover=1.0 时 = turnover_cost_pct，因等权下逐只占比与组合占比同值）
    """
    if model == 'legacy':
        return LEGACY_COST
    if model == 'real':
        return turnover_cost_pct(capital, position_count, turnover)
    raise ValueError("model must be 'legacy' or 'real', got %r" % (model,))


# ──────────────────────────────────────────────────────────────────────────
def _selftest():
    """逐条断言派单要求的三个读数 + 阳性/阴性对照。失败即抛 AssertionError。"""
    cap, npos = 100000.0, 50
    per_pos = cap / npos                                   # 2000 元

    # 锚点 1：单次全换 = 0.752%
    single = round_trip_cost(per_pos)
    assert abs(single['fee'] - 15.04) < 1e-9, single
    assert abs(single['pct'] - 0.00752) < 1e-12, single
    print('single_pct  = %.3f%%   (期望 0.752%%)' % (100 * single['pct']))

    # 锚点 2：周频年成本 = 39.1%
    yw = annual_cost_pct(cap, npos, 52)
    assert abs(yw - 0.39104) < 1e-12, yw
    print('year_pct_wk = %.2f%%   (期望 39.10%%)' % (100 * yw))

    # 锚点 3：月频年成本 = 9.02%
    ym = annual_cost_pct(cap, npos, 12)
    assert abs(ym - 0.09024) < 1e-12, ym
    print('year_pct_mo = %.2f%%   (期望 9.02%%)' % (100 * ym))

    # 阳性对照：极小金额（1000 元）买入 => 佣金必须命中 5 元下限
    small = side_cost(1000.0, 'buy')
    assert small['breakdown']['commission'] == MIN_COMMISSION, small
    print('阳性对照 1000 元买入: 佣金 = %.2f 元（命中下限）' % small['breakdown']['commission'])

    # 阴性对照：大额（1e6）买入 => 佣金回到万2.5 档
    big = side_cost(1e6, 'buy')
    assert abs(big['breakdown']['commission'] - 250.0) < 1e-9, big
    print('阴性对照 100 万买入: 佣金 = %.2f 元（万2.5 档）' % big['breakdown']['commission'])

    # 旧口径对照
    print('legacy COST = %.3f%%（固定双向，不含最低佣金）' % (100 * LEGACY_COST))
    assert cost_for_model('legacy', cap, npos) == 0.002
    assert abs(cost_for_model('real', cap, npos) - 0.00752) < 1e-12
    print('OK: 全部断言通过')


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    _selftest()
