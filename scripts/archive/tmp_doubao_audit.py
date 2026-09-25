import os, glob, datetime, re

base = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data', 'Default', 'agent_infra', 'to')
rows = []
for lr in os.listdir(base):
    d = os.path.join(base, lr)
    if not os.path.isdir(d):
        continue
    m = os.path.getmtime(d)
    dt = datetime.datetime.fromtimestamp(m)
    if dt.date() != datetime.date(2026, 9, 10):
        continue
    files = glob.glob(os.path.join(d, 'task_outputs', '*', 'output.log'))
    txt = ''
    for f in files:
        try:
            txt += open(f, encoding='utf-8', errors='replace').read() + '\n'
        except Exception as e:
            txt += 'ERR %s' % e
    rows.append((dt, lr, len(txt), txt))

rows.sort()
for dt, lr, n, txt in rows:
    head = re.sub(r'\s+', ' ', txt)[:300]
    print('=== %s  %s  (%d chars)' % (dt.strftime('%H:%M:%S'), lr, n))
    print('   ', head)
    for kw in ('自学', '空闲', '能力缺口', '轮询', 'pending'):
        if kw in txt:
            print('    HIT %s' % kw)
