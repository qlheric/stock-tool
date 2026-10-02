# -*- coding: utf-8 -*-
"""成本口径对照驱动（派单 20261002-2105 §二.3）。

对 N 个配置（周频/月频 × top20/50）各跑 `dsh_combo_oos_validate.py` 两次
（--cost-model=legacy 与 real），解析其末行 __JSON__ 汇总，输出：

  配置 | 口径 | DGS 累计% | DGS 超额% | DGS 夏普 | DGS 回撤% || DG 累计% | DG 超额% | DG 夏普

超额定义（本单口径，供复核）：excess_cum = (1 + 组合累计) / (1 + 基准累计) - 1
基准 = 同日同票粒度全市场等权、同持有期、不计成本。
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'dsh_combo_oos_validate.py')
PY = sys.executable
CONFIGS = [(5, 20), (5, 50), (21, 20), (21, 50)]   # (rebal, topn)；rebal 5=周频 21=月频
SEG = '全样本'


def run(model, rebal, topn):
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    cmd = [PY, SCRIPT, '--cost-model=%s' % model, '--rebal=%d' % rebal,
           '--topn=%d' % topn, '--capital=100000']
    out = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', env=env)
    for line in reversed(out.stdout.splitlines()):
        if line.startswith('__JSON__'):
            return json.loads(line[len('__JSON__'):])
    sys.stderr.write(out.stdout[-2000:] + '\n' + out.stderr[-2000:])
    raise RuntimeError('no __JSON__ from %s' % cmd)


def excess(strat_cum, bench_cum):
    return 100.0 * ((1 + strat_cum / 100.0) / (1 + bench_cum / 100.0) - 1.0)


def main():
    rows = {}
    for rebal, topn in CONFIGS:
        label = '%s top%d' % ('周频' if rebal == 5 else '月频', topn)
        for model in ('legacy', 'real'):
            j = run(model, rebal, topn)
            d = j['segs'][SEG]
            rows[(label, model)] = d
            print('  [done] %s / %s' % (label, model), file=sys.stderr)

    print('\n=== 成本口径对照（%s 段 · capital=10 万）===' % SEG)
    print('%-12s %-7s %10s %10s %8s %9s | %10s %10s %8s' % (
        '配置', '口径', 'DGS累计%', 'DGS超额%', 'DGS夏普', 'DGS回撤%',
        'DG累计%', 'DG超额%', 'DG夏普'))
    for rebal, topn in CONFIGS:
        label = '%s top%d' % ('周频' if rebal == 5 else '月频', topn)
        bench = rows[(label, 'real')]['bench']['cum']   # 基准与口径无关（不扣成本）
        for model in ('legacy', 'real'):
            d = rows[(label, model)]
            dgs, dg = d['DGS'], d['DG']
            print('%-12s %-7s %10.2f %10.2f %8.2f %9.2f | %10.2f %10.2f %8.2f' % (
                label, model, dgs['cum'], excess(dgs['cum'], bench), dgs['sharpe'], dgs['dd'],
                dg['cum'], excess(dg['cum'], bench), dg['sharpe']))

    print('\n基准（等权全市场，同粒度不扣成本）：')
    for rebal, topn in CONFIGS:
        label = '%s top%d' % ('周频' if rebal == 5 else '月频', topn)
        b = rows[(label, 'real')]['bench']
        print('  %-12s 累计 %7.2f%% ｜ 夏普 %5.2f' % (label, b['cum'], b['sharpe']))

    print('\n结论标注（超额 = (1+组合累计)/(1+基准累计)-1）：')
    for rebal, topn in CONFIGS:
        label = '%s top%d' % ('周频' if rebal == 5 else '月频', topn)
        bench = rows[(label, 'real')]['bench']['cum']
        for k in ('DGS', 'DG'):
            ex_leg = excess(rows[(label, 'legacy')][k]['cum'], bench)
            ex_real = excess(rows[(label, 'real')][k]['cum'], bench)
            flag = '  <== 翻负' if (ex_leg > 0 >= ex_real) else ''
            print('  %-12s %-4s 超额 legacy %+7.2f%% -> real %+7.2f%%%s' % (
                label, k, ex_leg, ex_real, flag))


if __name__ == '__main__':
    main()
