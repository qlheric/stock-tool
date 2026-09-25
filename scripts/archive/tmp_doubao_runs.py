import os, datetime, glob, re

base = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data', 'Default', 'agent_infra', 'to')
rows = []
for lr in os.listdir(base):
    d = os.path.join(base, lr)
    if not os.path.isdir(d):
        continue
    files = [os.path.join(r, f) for r, _, fs in os.walk(d) for f in fs]
    if not files:
        rows.append((os.path.getmtime(d), lr, []))
        continue
    m = max(os.path.getmtime(f) for f in files)
    rows.append((m, lr, files))
rows.sort(reverse=True)
for m, lr, files in rows:
    dt = datetime.datetime.fromtimestamp(m)
    if dt < datetime.datetime(2026, 9, 9):
        continue
    print('=== %s %s  files=%d' % (dt.strftime('%m-%d %H:%M:%S'), lr, len(files)))
    for f in files:
        sz = os.path.getsize(f)
        head = ''
        if sz:
            head = re.sub(r'\s+', ' ', open(f, encoding='utf-8', errors='replace').read())[:180]
        print('    %-58s %6d  %s' % (os.path.basename(os.path.dirname(f)) + '/' + os.path.basename(f), sz, head))
