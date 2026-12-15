"""WB 提速外部节拍器：每 10 分钟把两条轮询 automation 的 next_run_at 推到 ~2 分钟后。

为什么需要：wb 引擎实测未加载新 rrule（FREQ=MINUTELY;INTERVAL=15），仍按旧节奏算下次触发；
平台又不开放外部唤醒 → 只能从外部（改库 next_run_at）给打铃。10 分钟推一次 → 实际 ≈ 每 12 分钟一轮。
"""
import sqlite3, os, sys, datetime

sys.stdout.reconfigure(encoding='utf-8')
DB = os.path.expanduser('~/.workbuddy/workbuddy.db')
IDS = ('a8482a0e-58b9-4597-bded-740b3ff3a032', '8a284f93-bc41-4199-ba70-6286e4f587c0')
AHEAD_MS = 120 * 1000     # 推到 2 分钟后
now_ms = int(datetime.datetime.now().timestamp() * 1000)

c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
out = []
for r in c.execute('select id,name,next_run_at,rrule,status from automations'):
    if r['id'] not in IDS:
        continue
    old = r['next_run_at']
    old_s = datetime.datetime.fromtimestamp(old / 1000).strftime('%H:%M:%S') if old else 'None'
    new = now_ms + AHEAD_MS
    # 若原 next 仍在未来 5 分钟内（即将自然触发），不干预，避免抢拍
    if old and 0 < (old - now_ms) <= 5 * 60 * 1000:
        out.append('%s: 保持 %s（即将自然触发）' % (r['name'], old_s))
        continue
    c.execute('update automations set next_run_at=? where id=?', (new, r['id']))
    out.append('%s: next %s -> %s' % (r['name'], old_s,
               datetime.datetime.fromtimestamp(new / 1000).strftime('%H:%M:%S')))
c.commit()
print('; '.join(out) if out else 'no matching automation')
