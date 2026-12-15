"""WB 定时任务体检（老大 02:3x 要求"看下他目前的定时任务有没有问题"）

检查维度：
  1. 全库 automations：状态/调度/owner/model/next_run（沿用 §15.5 四查齐备）
  2. 两条轮询器：rrule 是否 15 分钟、next_run 是否合理、窗口是否落在加班时段
  3. 最近 24h 运行记录：成功率、间隔是否符合预期（15 分钟 vs 实际）
  4. 已知风险点：22:00 战报生成（owner 修复后首次触发）、执行时长、错峰
"""
import sqlite3, os, sys, datetime, json

sys.stdout.reconfigure(encoding='utf-8')
DB = os.path.expanduser('~/.workbuddy/workbuddy.db')
c = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row
now = datetime.datetime.now()
now_ms = int(now.timestamp() * 1000)


def ts(v):
    if not v:
        return '—'
    try:
        return datetime.datetime.fromtimestamp(v / 1000).strftime('%m-%d %H:%M:%S')
    except Exception:
        return str(v)


print('=== 一、全部 automations 体检（当前 %s）===' % now.strftime('%H:%M:%S'))
bad = []
for r in c.execute('select id,name,status,schedule_type,rrule,scheduled_at,next_run_at,model_id,owner_user_id,owner_status,permission_mode from automations order by name'):
    d = dict(r)
    issues = []
    if d['status'] != 'ACTIVE':
        issues.append('状态=%s' % d['status'])
    if not d['model_id']:
        issues.append('model_id 空')
    if not d['owner_user_id']:
        issues.append('owner 空')
    if d['owner_status'] != 'confirmed':
        issues.append('owner_status=%s' % d['owner_status'])
    if d['schedule_type'] == 'recurring' and not d['next_run_at']:
        issues.append('next_run 空（recurring）')
    nxt = d['next_run_at']
    overdue = ''
    if nxt and nxt < now_ms - 5 * 60 * 1000:
        overdue = ' ⏰逾期%.0f分钟' % ((now_ms - nxt) / 60000)
    flag = '⚠️ ' if issues else '✅ '
    print('%s%-32s %-9s %-22s next=%s%s' % (flag, d['name'][:32], d['status'], d['rrule'] or d['schedule_type'],
                                            ts(nxt), overdue))
    if issues:
        print('      问题: %s' % ', '.join(issues))
        bad.append((d['name'], issues))

print('\n=== 二、两条轮询器专项（提速后）===')
ids = ('a8482a0e-58b9-4597-bded-740b3ff3a032', '8a284f93-bc41-4199-ba70-6286e4f587c0')
for r in c.execute('select id,name,rrule,next_run_at,status from automations'):
    if r['id'] not in ids:
        continue
    st = c.execute('select last_run_at,last_error,running from automation_runtime_state where automation_id=?', (r['id'],)).fetchone()
    print('  %-36s rrule=%s' % (r['name'], r['rrule']))
    print('     next=%s | last_run=%s | running=%s | err=%s' % (
        ts(r['next_run_at']), ts(st['last_run_at']) if st else '—',
        st['running'] if st else '—', (st['last_error'] if st else None) or '无'))

print('\n=== 三、最近 24h 运行记录（按 automation 聚合）===')
cut = now_ms - 24 * 3600 * 1000
agg = {}
rows = list(c.execute('select automation_id,created_at,runs_json from automation_runs where created_at>=? order by created_at', (cut,)))
for r in rows:
    agg.setdefault(r['automation_id'], []).append(r['created_at'])
name_of = {x['id']: x['name'] for x in c.execute('select id,name from automations')}
for aid, times in sorted(agg.items(), key=lambda kv: -len(kv[1])):
    gaps = [(times[i] - times[i - 1]) / 60000 for i in range(1, len(times))]
    gap_s = ('间隔 中位 %.1f 分 / 最小 %.1f / 最大 %.1f' % (
        sorted(gaps)[len(gaps) // 2], min(gaps), max(gaps))) if gaps else '仅 1 次'
    print('  %-34s 运行 %2d 次 | 最近 %s | %s' % (
        (name_of.get(aid) or aid)[:34], len(times), ts(times[-1]), gap_s))

print('\n=== 四、外部节拍器 jobs（DSH 建的 timer job）===')
try:
    jobs = json.load(open(os.path.expanduser('~/.dsh/timer-agent/jobs.json'), encoding='utf-8'))
    for j in jobs:
        s = j.get('schedule') or {}
        if 'WB' in (j.get('title') or '') or 'Dispatch Watcher' in (j.get('title') or ''):
            print('  %-40s cron=%s | next=%s | enabled=%s' % (
                j.get('title'), s.get('cron'),
                datetime.datetime.fromtimestamp(s['nextRunAt'] / 1000).strftime('%m-%d %H:%M') if s.get('nextRunAt') else '—',
                s.get('enabled')))
except Exception as e:
    print('  ERR', e)

print('\n=== 结论 ===')
print('  四查齐备问题项：%d 个' % len(bad))
for n, i in bad:
    print('   ⚠️ %s -> %s' % (n, ', '.join(i)))
