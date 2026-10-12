# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""⑪ 候选池埋点 —— **活体检查**（`AGENTS.md v1.8.42`：拿不出会红的检查 = 该口径未生效）

## 为什么需要它
`refine_shadow_service.record()` 的整个影子块是**「绝不抛出」**设计（影子坏掉不许影响选股）——
这是对的取舍，但代价是：**埋点静默死掉时，没有任何东西会告诉你**。
（同类前科：2026-09-11 `in_gate_stopped` 是死代码，假完成态存活 13 小时才被发现。）

## 判据：用**同一次调用的两个产物**互校（不需要交易日历）
`record()` 里**同一个 try 块**先写 CSV 台账、再写池表：
  ① `…/refine_shadow/shadow_ledger.csv`（每行一次选股，含 `date`）
  ② `shadow_pool.db` 的 `pool` 表（`date` 列）
⇒ **凡台账里出现过的 `date`（且 ≥ 埋点上线日），池表里必须有该 `date` 的行**；
   **台账有、池没有 = 池写入静默失败 ⇒ 报红**。

## 观测面声明（v1.8.39②）
本检查的覆盖窗口 = **台账中 ≥ `INSTALL_DATE` 的日期集合**。
- 台账不存在 / 无 ≥ 上线日的记录 ⇒ **观测面为空**，本检查**无区分力**，报「观测面为空」且**不算通过**（`EMPTY`，非 0 退出但语义不同）。
- `INSTALL_DATE = 2026-09-20`（埋点上线日，取 `refine_shadow_service.py` mtime 当日）：**早于它的日期本就没有埋点**，必须排除，
  否则检查会在「埋点之前的历史选股日」上**永久报红**（= 判据自己制造假阳性）。

用法：
    python dsh_shadow_pool_liveness.py            # 真检查
    python dsh_shadow_pool_liveness.py --selftest # 阳性对照：证明它会红
退出码：0=通过 / 1=静默失败（红） / 2=观测面为空（未知，非通过） / 3=用法或内部错
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sqlite3
import sys

SERVICE = r'G:\workagent1\stock-tool\backend\app\services\refine_shadow_service.py'
INSTALL_DATE = '2026-09-20'      # 埋点上线日（见本文件头「观测面声明」）

# ------------------------------------------------------------------ 已知缺口登记（2026-10-13 DSH 加）
#
# 为什么要有它：本检查的判据是「台账有 ⇒ 池必须有」。但**有些缺口是不可补的** ——
# 若一律判红，就会变成**永久假红 ⇒ 人对红麻木**（正是本检查要防的那类病）。
# 因此把「**有据、已查明、不可补**」的缺口登记在此：**不判红**，但**每次运行都照原样打印**
# —— **不隐藏、不静默**。未登记的缺失**照旧判红**（红的分辨力不被削弱）。
#
# 入库门槛（三样缺一不可，否则不许往这里加）：
#   ① 缺口日期；② **成因**（要有可复算证据）；③ **为什么不可补**（写清卡在哪）。
# 任何人要把一条红移进这里，必须同时补上这三样 —— 这是本登记表的**唯一准入条件**。
KNOWN_GAPS: dict[str, dict[str, str]] = {
    '2026-10-08': {
        'cause': '当日全市场 `kline_daily` 的 `pct_chg`／`pre_close` **整列 NULL**（5,557/5,557；P0-DQ 记的第一类真缺陷）'
                 '⇒ 池写入当天拿不到可用涨幅数据，`record_pool` 的 `except` 把异常吞进 `_log` ⇒ **静默失败**。'
                 '（`refine_shadow_service.record_pool` 是「绝不抛出」设计 —— 影子坏掉不影响选股，这是对的取舍，'
                 '代价就是静默，本检查正是它的补丁。）',
        'unfillable': '**不可忠实补写**：整条选股链只对"最新交易日"工作（`screener_service._latest_market_date(db)` ＋ '
                      '`assert_indicator_ready(db)`），**没有历史日期模式**；`refine_stocks()` 与 `_shadow_record()` 也都不收日期。'
                      '且该日**完整候选池从未落盘**（台账只存 top10 两份），'
                      '`scripts/replay_shadow_write.py` 是**另一张影子表**（`strategy_evolution_replay`）与本池无关。'
                      '⇒ 只能留下缺口并把成因钉住，不用"残缺池"冒充完整池去骗绿。',
        'verified_at': '2026-10-13',
    },
}


# ------------------------------------------------------------------ 常量同源（禁手抄路径）
def paths_from_service(src_text: str) -> dict:
    """从服务件里**原样取出**路径常量 —— 与 `replay_shadow_write` 的「键集同源」同一手法。
    解析失败 = fail-closed（不猜路径）。"""
    out = {}

    def grab(name):
        m = re.search(r'^%s\s*=\s*(?:os\.path\.join\(|r?[\'"])(.+)$' % name, src_text, re.M)
        if not m:
            return None
        line = m.group(0)
        # POOL_DB = os.path.join(POOL_DIR, "shadow_pool.db")
        mj = re.search(r'os\.path\.join\(\s*(\w+)\s*,\s*[\'"]([^\'"]+)[\'"]\s*\)', line)
        if mj:
            base = out.get(mj.group(1))
            return os.path.join(base, mj.group(2)) if base else None
        ms = re.search(r'[\'"]([^\'"]+)[\'"]', line)
        return ms.group(1) if ms else None

    for k in ('SHADOW_DIR', 'POOL_DIR', 'DB'):
        v = grab(k)
        if v:
            out[k] = v
    out['LEDGER'] = os.path.join(out['SHADOW_DIR'], 'shadow_ledger.csv') if 'SHADOW_DIR' in out else None
    out['POOL_DB'] = os.path.join(out['POOL_DIR'], 'shadow_pool.db') if 'POOL_DIR' in out else None
    return out


def latest_kline_date(db: str) -> str | None:
    """生产库里 `kline_daily` 的最新交易日 —— 充当"数据已到"的神谕（消节假日假阳性）。
    只读连接（`mode=ro`）；元数据面 `-shm` 仍会被触碰（v1.8.39②）。"""
    if not os.path.exists(db):
        return None
    con = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
    try:
        r = con.execute('select max(trade_date) from kline_daily').fetchone()
        return r[0] if r else None
    except sqlite3.Error:
        return None
    finally:
        con.close()


# ------------------------------------------------------------------ 纯函数：判据（可喂合成样本）
def ledger_dates(ledger_path: str) -> list[str]:
    if not os.path.exists(ledger_path):
        return []
    with io.open(ledger_path, encoding='utf-8', newline='') as f:
        return [r['date'] for r in csv.DictReader(f) if r.get('date')]


def pool_dates(pool_db: str) -> set[str]:
    if not os.path.exists(pool_db):
        return set()
    con = sqlite3.connect('file:%s?mode=ro' % pool_db.replace('\\', '/'), uri=True)
    try:
        return {r[0] for r in con.execute('select distinct date from pool')}
    except sqlite3.Error:
        return set()
    finally:
        con.close()


def check(l_dates: list[str], p_dates: set[str], install: str = INSTALL_DATE,
          latest_data_date: str | None = None) -> dict:
    """两种失败模式都要抓（**用 kline_daily 的"最新已有数据的交易日"当神谕**，从而消掉节假日假阳性）：

    ① **整个影子钩子没跑**：kline_daily 已有最新交易日 D（≥ 上线日）有数据，而台账里没有 D ⇒ 红；
    ② **只有池写入静默失败**：台账里有 D、池表没有 D ⇒ 红。

    D < 上线日 ⇒ `EMPTY`（观测面不含，本检查无区分力）——**不是通过**。
    """
    window = sorted({d for d in l_dates if d >= install})
    D = latest_data_date
    if D is None or D < install:
        return {'verdict': 'EMPTY', 'missing': [], 'window': window, 'latest': D,
                'why': '最新有数据的交易日 %s < 埋点上线日 %s ⇒ 观测面为空，本检查无区分力'
                       % (D, install)}
    if D not in set(l_dates):
        return {'verdict': 'FAIL', 'missing': [D], 'window': window, 'latest': D,
                'why': 'kline_daily 已有 %s 的数据，但影子**台账里没有 %s** '
                       '⇒ 整个影子钩子（台账+池）静默没跑' % (D, D)}
    missing = [d for d in window if d not in p_dates]
    return {'verdict': 'FAIL' if missing else 'PASS', 'missing': missing, 'window': window,
            'latest': D,
            'why': '' if not missing else '台账有这些选股日、池表没有 ⇒ 池写入静默失败'}


# ------------------------------------------------------------------ 阳性对照
def selftest() -> int:
    print('=== 阳性对照：证明这道检查真的会红 ===')
    ok = True
    D = '2026-09-21'

    # ① 整个钩子没跑：数据已到、台账为空
    r = check([], set(), latest_data_date=D)
    a = (r['verdict'] == 'FAIL' and r['missing'] == [D])
    ok &= a
    print('  %s 数据已到但台账为空 ⇒ %s（%s）' % ('✅' if a else '❌', r['verdict'], r['why'][:40]))

    # ② 只有池写入死：台账有 D、池没有
    r2 = check([D], set(), latest_data_date=D)
    b = (r2['verdict'] == 'FAIL' and r2['missing'] == [D])
    ok &= b
    print('  %s 台账有 D / 池没有 D ⇒ %s' % ('✅' if b else '❌', r2['verdict']))

    # ③ 两者齐全 ⇒ 绿
    r3 = check([D], {D}, latest_data_date=D)
    c = r3['verdict'] == 'PASS'
    ok &= c
    print('  %s 台账与池一致 ⇒ %s' % ('✅' if c else '❌', r3['verdict']))

    # ④ 历史日必须排除（否则判据自己制造永久假阳性）
    r4 = check(['2026-09-18'], {'2026-09-21'}, latest_data_date='2026-09-21')
    d = (r4['verdict'] == 'FAIL')   # 台账缺 D ⇒ 模式①红；且 09-18 不进窗口
    ok &= d and r4['missing'] == [D]
    print('  %s 混入上线日前的 09-18 ⇒ 缺失只报 %s（不含 09-18）' % ('✅' if d else '❌', r4['missing']))

    # ⑤ 数据还没到（D < 上线日）⇒ 必须 EMPTY，不是 PASS
    r5 = check([], set(), latest_data_date='2026-09-18')
    e = r5['verdict'] == 'EMPTY'
    ok &= e
    print('  %s 最新数据日 < 上线日 ⇒ 判 %s（不是 PASS）' % ('✅' if e else '❌', r5['verdict']))

    print('\n阳性对照%s' % ('全过：两种失败模式都会红，且会绿/会 EMPTY' if ok else '**有项未过**'))
    return 0 if ok else 3


# ------------------------------------------------------------------ 主流程
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='⑪ 候选池埋点活体检查')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--service', default=SERVICE, help='服务件路径（常量从此解析，禁手抄）')
    ap.add_argument('--json', help='结果落 JSON')
    ap.add_argument('--empty-ok', action='store_true',
                    help='观测面为空时返回 0（给定时任务用，避免节假日/数据未到时在台账里假红）；'
                         '**语义仍是"不是通过"**，输出会照写')
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    src = io.open(args.service, encoding='utf-8').read()
    p = paths_from_service(src)
    if not p.get('LEDGER') or not p.get('POOL_DB'):
        print('❌ 无法从服务件解析出 LEDGER / POOL_DB（fail-closed，不猜路径）')
        print('   解析到 =', p)
        return 3

    print('=== ⑪ 候选池埋点活体检查 ===')
    print('  台账 =', p['LEDGER'])
    print('  池库 =', p['POOL_DB'])
    l_dates, p_dates = ledger_dates(p['LEDGER']), pool_dates(p['POOL_DB'])
    latest = latest_kline_date(p.get('DB') or '')
    print('  神谕 kline_daily 最新交易日 = %s（库 %s）' % (latest, p.get('DB')))
    print('  台账记录数 = %d（distinct 日期 %d）· 池 distinct 日期 = %d'
          % (len(l_dates), len(set(l_dates)), len(p_dates)))
    r = check(l_dates, p_dates, latest_data_date=latest)
    print('  覆盖窗口（≥ %s 的选股日）= %s' % (INSTALL_DATE, r['window'] or '(空)'))

    if args.json:
        import json
        with io.open(args.json, 'w', encoding='utf-8') as f:
            json.dump({'ledger': p['LEDGER'], 'pool_db': p['POOL_DB'], 'db': p.get('DB'), **r}, f,
                      ensure_ascii=False, indent=2)

    if r['verdict'] == 'PASS':
        print('  ✅ 通过：窗口 %s 内每个选股日池表都有行（最新数据日 %s）' % (r['window'], r['latest']))
        return 0
    if r['verdict'] == 'EMPTY':
        print('  ⚪ 观测面为空：%s' % r['why'])
        print('     （**这不是通过**。埋点 %s 上线、最新有数据的交易日是 %s ⇒ 尚未经历交易日，属预期未触发。）'
              % (INSTALL_DATE, r['latest']))
        return 0 if args.empty_ok else 2
    # 2026-10-13：把「已知缺口（有据·不可补）」从红里分出来 —— 但**照原样打印**，不隐藏
    known = [d for d in r['missing'] if d in KNOWN_GAPS]
    unexplained = [d for d in r['missing'] if d not in KNOWN_GAPS]
    if known:
        print('  📌 已知缺口 %d 个（不判红；成因与"不可补"依据见脚本 KNOWN_GAPS 登记）' % len(known))
        for d in known:
            print('     · %s — %s' % (d, KNOWN_GAPS[d]['cause'][:110]))
            print('       不可补：%s' % KNOWN_GAPS[d]['unfillable'][:110])
    if not unexplained:
        print('  ✅ 通过（除上述已知缺口外，窗口 %s 内其余选股日池表都有行；最新数据日 %s）' % (r['window'], r['latest']))
        return 0
    print('  ❌ 静默失败：%s' % r['why'])
    for d in unexplained:
        print('     缺 %s（**未登记为已知缺口** ⇒ 判红）' % d)
    return 1


if __name__ == '__main__':
    sys.exit(main())
