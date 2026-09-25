import os, datetime, glob, re

base = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data', 'Default', '.doubao', 'agent_mode', 'workspace', '.sessions')
print('exists', os.path.exists(base))
rows = []
for d in os.listdir(base):
    p = os.path.join(base, d)
    if not os.path.isdir(p):
        continue
    m = max([os.path.getmtime(os.path.join(r, f)) for r, _, fs in os.walk(p) for f in fs] or [os.path.getmtime(p)])
    rows.append((m, d))
rows.sort(reverse=True)
for m, d in rows[:30]:
    print(datetime.datetime.fromtimestamp(m).strftime('%m-%d %H:%M:%S'), d)
