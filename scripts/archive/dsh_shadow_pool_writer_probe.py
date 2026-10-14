# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""⑪ 候选池埋点 **写入器端到端亲测**（用真实交易日 2026-09-18 的真秩表，落临时库）。

为什么必须今天做（老大 2026-09-20 令「还有任务不要拖周一」）：
  活体检查只能**发现**静默失败；但"写入器到底能不能写"这件事**今天就能验完**，
  不必等到下个交易日。若写入器有问题，今天发现 vs 周一发现，差一整个交易日。

关键难点：`record_pool()` 是**「绝不抛出」**设计（坏了只 `_log` 一行、返回 0）。
  ⇒ 只看返回值分不清"正常 0 行"与"异常被吞"，**必须截获 `_log`** 才能看见真相。

安全：只改**内存里的模块常量**（`POOL_DB/POOL_DIR` 指向临时目录）；**不碰生产池库**；
      不写生产；退出时删临时目录。
"""
from __future__ import annotations

import io
import os
import shutil
import sqlite3
import sys
import tempfile

BACKEND = r'G:\workagent1\stock-tool\backend'
PROD_POOL = r'G:\workagent1\shadow_pool\shadow_pool.db'
TEST_DATE = '2026-09-18'      # 上一交易日（kline_daily 实测最新 = 2026-09-18）
sys.path.insert(0, BACKEND)

ok = True


def say(pass_, label, extra=''):
    global ok
    ok &= bool(pass_)
    print('  %s %s%s' % ('✅' if pass_ else '❌', label, ('  ' + extra) if extra else ''))


print('=== ⑪ 写入器端到端亲测 ===')
print('  测试日 =', TEST_DATE, '（真秩表来源 = 生产库只读）')

# ---- 1) 能否 import（import 失败 = 周一必炸，今天就要知道）----
try:
    from app.services import refine_shadow_service as R
    say(True, '模块可 import', 'POOL_DB=%s' % R.POOL_DB)
except Exception as exc:
    say(False, '模块 import 失败 —— 这一条今天就得修', repr(exc))
    sys.exit(1)

# ---- 2) 截获被吞的异常 ----
swallowed: list[str] = []
R._log = lambda m: swallowed.append(str(m))

# ---- 3) 真秩表（这是 record_pool 的必需前置）----
try:
    ranks = R._market_ranks(TEST_DATE)
except Exception as exc:
    ranks = {}
    say(False, '_market_ranks 抛异常', repr(exc))
say(bool(ranks), '_market_ranks(%s) 非空' % TEST_DATE, '秩表 %d 个代码' % len(ranks))

if not ranks:
    print('  ⇒ 前置不成立（该日无秩表）⇒ 本测试**无法判定**，不是"通过"')
    sys.exit(2)

# ---- 4) 造合成候选池（代码取自真秩表，保证能过 "code in ranks" 过滤）----
codes = sorted(ranks)[:12]
pool = [{'ts_code': c, 'name': '试%s' % c[-2:], 'signal_score': 1.0 + i * 0.1,
         'refine_score': 50.0 + i, 'trend_level': (i % 5) + 1} for i, c in enumerate(codes)]
real_top = pool[:3]                      # 真实榜取前 3 ⇒ in_real_top 应为 1,1,1,0,0...
print('  合成候选池 = %d 个代码（real_top = 前 3）' % len(pool))

# ---- 5) 落临时库（只改内存常量）----
tmp = tempfile.mkdtemp(prefix='pooltest_')
R.POOL_DIR = tmp
R.POOL_DB = os.path.join(tmp, 'shadow_pool.db')
R.POOL_ARCHIVE_DIR = os.path.join(tmp, 'archive')
n = R.record_pool(pool, real_top, TEST_DATE, 'screener_selftest')
say(n == len(pool), 'record_pool 返回行数 = %d（期望 %d）' % (n, len(pool)))
say(not swallowed, '无被吞异常', '；'.join(swallowed)[:160] if swallowed else '')

# ---- 6) 真读回：行数 / in_real_top / 秩字段非空 / upsert 幂等 ----
try:
    con = sqlite3.connect(R.POOL_DB)
    cnt = con.execute('select count(*) from pool').fetchone()[0]
    nreal = con.execute('select count(*) from pool where in_real_top=1').fetchone()[0]
    nulls = con.execute('select count(*) from pool where r60_rank is null or amt_rank is null').fetchone()[0]
    con.close()
    say(cnt == len(pool), '库里行数 = %d' % cnt)
    say(nreal == 3, 'in_real_top=1 的行 = %d（期望 3）' % nreal)
    say(nulls == 0, '秩字段无空值', 'null=%d' % nulls)
except Exception as exc:
    say(False, '读回失败', repr(exc))

# ---- 7) 幂等：同键再写一次不得增行 ----
n2 = R.record_pool(pool, real_top, TEST_DATE, 'screener_selftest')
con = sqlite3.connect(R.POOL_DB)
cnt2 = con.execute('select count(*) from pool').fetchone()[0]
con.close()
say(cnt2 == len(pool), '幂等复写后行数仍 = %d（返回 %d）' % (cnt2, n2))

# ---- 8) schema 漂移：临时库 vs 生产池库 ----
try:
    def ddl(p):
        c = sqlite3.connect('file:%s?mode=ro' % p.replace('\\', '/'), uri=True)
        s = c.execute("select sql from sqlite_master where name='pool'").fetchone()
        c.close()
        return ' '.join((s[0] or '').split()) if s else ''
    a, b = ddl(R.POOL_DB), ddl(PROD_POOL)
    say(a == b, '与生产池库 schema 逐字一致' if a == b else '**schema 与生产池库不一致**')
    if a != b:
        print('      临时:', a[:200])
        print('      生产:', b[:200])
except Exception as exc:
    say(False, 'schema 比对失败', repr(exc))

shutil.rmtree(tmp, ignore_errors=True)
print()
print('结论：', '✅ 写入器今天验通了（周一不必等）' if ok else '❌ 有未通过项 —— 今天必须修')
sys.exit(0 if ok else 1)
