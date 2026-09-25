"""修复 WB 停摆的定时任务：把停滞在过去的 next_run_at 推到下一个合法未来点。

发现（2026-09-11 02:3x 体检）：
  - 每日17:00工作小结   : ACTIVE 但 next=09-06 17:00（停滞 4.4 天），last_run=09-05 17:01
  - 每周一17:00团队周战报: ACTIVE 但 next=09-07 17:00（停滞 3.4 天），last_run=08-31 17:01
  - 两者都是"跑完最后一次后 next 不再推进"的静默停摆（与 timer 引擎 overdue 不补跑同族）
处置：按 rrule 计算下一个未来触发点并写回 next_run_at（改前备份库）。
"""
import sqlite3, os, shutil, sys, datetime

sys.stdout.reconfigure(encoding='utf-8')
DB = os.path.expanduser('~/.workbuddy/workbuddy.db')
ts = datetime.datetime.now().strftime('%Y%m%d-%H%M')
bak = r'G:\workagent1\automation-backups\workbuddy-%s-pre-nextrun-fix.db' % ts
shutil.copy2(DB, bak)
print('备份 ->', bak)

now = datetime.datetime.now()
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
now_ms = int(now.timestamp() * 1000)

def next_daily(hh, mm):
    t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if t <= now:
        t += datetime.timedelta(days=1)
    return t

def next_weekly(weekday, hh, mm):
    t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    days = (weekday - t.weekday()) % 7
    t += datetime.timedelta(days=days)
    if t <= now:
        t += datetime.timedelta(days=7)
    return t

plan = {
    '每日17:00工作小结': next_daily(17, 0),
    '每周一17:00团队周战报': next_weekly(0, 17, 0),     # 0 = 周一
}

print('\n=== 修复计划 ===')
for r in c.execute('select id,name,status,next_run_at,rrule from automations'):
    if r['name'] not in plan:
        continue
    target = plan[r['name']]
    old = datetime.datetime.fromtimestamp(r['next_run_at'] / 1000).strftime('%m-%d %H:%M') if r['next_run_at'] else '—'
    c.execute('update automations set next_run_at=?, updated_at=? where id=?',
              (int(target.timestamp() * 1000), now_ms, r['id']))
    print('  %-26s next %s -> %s  （rrule=%s）' % (r['name'], old, target.strftime('%m-%d %H:%M'), r['rrule']))
c.commit()

print('\n=== 复验 ===')
for r in c.execute('select name,status,next_run_at from automations order by name'):
    if r['name'] in plan or '轮询' in r['name']:
        nxt = datetime.datetime.fromtimestamp(r['next_run_at'] / 1000).strftime('%m-%d %H:%M') if r['next_run_at'] else '—'
        overdue = ''
        if r['next_run_at'] and r['next_run_at'] < now_ms - 60000:
            overdue = ' ⏰仍逾期'
        print('  %-30s %-8s next=%s%s' % (r['name'], r['status'], nxt, overdue))
