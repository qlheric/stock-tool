import sqlite3, os, shutil, datetime, sys

sys.stdout.reconfigure(encoding='utf-8')
DB = os.path.expanduser('~/.workbuddy/workbuddy.db')
ts = datetime.datetime.now().strftime('%Y%m%d-%H%M')
bak = r'G:\workagent1\automation-backups\workbuddy-%s-pre-overtime-window.db' % ts
shutil.copy2(DB, bak)
print('backup ->', bak, os.path.getsize(bak))

OLD_WIN = '- **有效窗口**：北京时间 08:00 – 22:30'
NEW_WIN = ('- **有效窗口**：北京时间 **07:00 – 次日 02:00**（⚠️ 2026-09-10 23:1x 老大拍板「今晚全员加班」，DSH 9-11 00:1x 把窗口从 08:00–22:30 延长到 07:00–02:00；'
           '**只要在窗口内且队列有 pending，一律即到即办**——执行纪律 v3 与窗口延长同时生效）')

OLD_EXIT = '如不在 08:00–22:30 区间'
NEW_EXIT = '如不在 07:00–02:00 区间'

OLD_FREQ = ('## 频率限制说明\n- 派单要求"每 30 分钟一次"；但 wb Automation 平台 RRULE 仅支持 FREQ=HOURLY/DAILY/WEEKLY/MONTHLY/YEARLY\n'
            '- 若本 automation 注册为 HOURLY;INTERVAL=1（每小时一次）——降频 50%，接受作为初始版本\n'
            '- 若平台升级支持 MINUTELY，则改 FREQ=MINUTELY;INTERVAL=30（30 分钟一次）\n'
            '- 频率问题在回执 DSH 时一并标注，等 DSH/老大定夺（不可自作主张改 frequency）')
NEW_FREQ = ('## 频率限制说明（2026-09-10 23:1x 更新）\n'
            '- **平台已支持 FREQ=MINUTELY**：DSH 已把本条 automation 改为 **FREQ=MINUTELY;INTERVAL=15（每 15 分钟）**——由库侧改，勿自行改回；\n'
            '- 提速背景：老大 23:1x「轮询机制改为直接发送、不要等待」；CLI 类员工（Claude）已上事件驱动秒级唤醒，平台类员工用"15 分钟打铃 + 到点即办"补偿；\n'
            '- 若发现触发间隔仍为 1 小时（引擎未加载新 rrule），在回执里报 DSH（属"行在库≠引擎加载"，由 DSH 处理）。')

c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
now_ms = int(datetime.datetime.now().timestamp() * 1000)
next_ms = now_ms + 15 * 60 * 1000

for r in c.execute("select id,name,prompt,next_run_at from automations where name like '%轮询%'"):
    p = r['prompt'] or ''
    changes = []
    for old, new, tag in ((OLD_WIN, NEW_WIN, '窗口'), (OLD_EXIT, NEW_EXIT, '窗口判断'), (OLD_FREQ, NEW_FREQ, '频率说明')):
        n = p.count(old)
        if n == 1:
            p = p.replace(old, new)
            changes.append('%s✓' % tag)
        else:
            changes.append('%s✗(x%d)' % (tag, n))
    c.execute('update automations set prompt=?, next_run_at=?, updated_at=? where id=?',
              (p, next_ms, now_ms, r['id']))
    print('%-38s %s | next=%s' % (r['name'], ' '.join(changes),
                                  datetime.datetime.fromtimestamp(next_ms / 1000).strftime('%H:%M:%S')))
c.commit()

print('\n--- verify ---')
for r in c.execute("select name,prompt,rrule,next_run_at from automations where name like '%轮询%'"):
    p = r['prompt']
    print(' ', r['name'], '| 07:00–02:00:', '07:00 – 次日 02:00' in p, '| v3:', '执行纪律 v3' in p,
          '| 15min 说明:', 'INTERVAL=15' in p, '| rrule', r['rrule'],
          '| next', datetime.datetime.fromtimestamp(r['next_run_at'] / 1000).strftime('%H:%M:%S'))
