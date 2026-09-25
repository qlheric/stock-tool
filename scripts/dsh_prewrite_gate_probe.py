# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""亲验写前闸门 `_prewrite_key_conflict`（派单 20260920-1731 §四 的验收线）。

用**内存 SQLite**，不碰生产库。验收判据 = 「拒写 = 零写入」：
  ① 撞键 ⇒ SystemExit（非 0）
  ② 撞键时目标库**行数一行未变**
  ③ 不撞键 ⇒ 放行（不抛）
  ④ 同批幂等复跑 ⇒ 不算冲突（放行）
"""
import importlib.util
import sqlite3
import sys

W = r'G:\workagent1\stock-tool\scripts\replay_shadow_write.py'
spec = importlib.util.spec_from_file_location('rsw', W)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

DDL = """CREATE TABLE strategy_evolution_replay (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  trade_date VARCHAR(10) NOT NULL, strategy_type VARCHAR(40) NOT NULL,
  symbol VARCHAR(10) NOT NULL, ts_code VARCHAR(16), name VARCHAR(30),
  score FLOAT, environment VARCHAR(10), emotion_phase VARCHAR(10), gate VARCHAR(10),
  direction VARCHAR(8), confidence VARCHAR(4), trend_level INTEGER, signal_score FLOAT,
  factors TEXT, pct_1d FLOAT, pct_3d FLOAT, pct_5d FLOAT, max_5d FLOAT,
  win_3d INTEGER, hit_3d INTEGER, entry_price FLOAT, stop_price FLOAT, risk_pct FLOAT,
  r_1d FLOAT, created_at VARCHAR(19), replay_batch VARCHAR(20), factor_snapshot TEXT,
  UNIQUE (trade_date, strategy_type, symbol)
)"""


def payload(date, sym, batch):
    return [(date, 'factor_panel', sym, sym + '.SH', sym, batch, '{}', '2026-09-20 17:50:00')]


def fresh(seed_batch='a5-20260911'):
    con = sqlite3.connect(':memory:')
    con.execute(DDL)
    con.execute("insert into strategy_evolution_replay (trade_date, strategy_type, symbol,"
                " replay_batch) values ('2026-09-11','factor_panel','600519',?)", (seed_batch,))
    con.commit()
    return con


def n(con):
    return con.execute('select count(*) from strategy_evolution_replay').fetchone()[0]


def run(label, expect_raise, con, rows, batch):
    before = n(con)
    raised, msg = False, ''
    try:
        m._prewrite_key_conflict(con, rows, batch)
    except SystemExit as e:
        raised, msg = True, str(e)
    after = n(con)
    ok = (raised == expect_raise) and (before == after)
    print('%s %s  期望抛=%s 实际抛=%s 行数 %d→%d %s'
          % ('✅' if ok else '❌', label, expect_raise, raised, before, after,
             '(零写入 ✅)' if before == after else '(**发生了写入** ❌)'))
    if raised:
        for ln in msg.splitlines()[:4]:
            print('      |', ln)
    return ok


print('=== 亲验写前闸门（内存库）===')
r1 = run('① 跨批撞键（载荷 pitd ≠ 库内 a5）', True,  fresh(),
         payload('2026-09-11', '600519', 'pitd20260911'), 'pitd20260911')
r2 = run('③ 不撞键（载荷换新日期）',        False, fresh(),
         payload('2026-09-14', '600519', 'pitd20260914'), 'pitd20260914')
r3 = run('④ 同批幂等复跑（库内已是本批）',  False, fresh('pitd20260911'),
         payload('2026-09-11', '600519', 'pitd20260911'), 'pitd20260911')
r4 = run('⑤ 空载荷',                        False, fresh(), [], 'pitd20260911')
print()
print('全部通过' if all([r1, r2, r3, r4]) else '有未通过项')
sys.exit(0 if all([r1, r2, r3, r4]) else 1)
