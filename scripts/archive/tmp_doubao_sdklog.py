import os, re, glob

d = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'sdk_storage', 'log')
if not os.path.isdir(d):
    d = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data', 'Default', 'sdk_storage', 'log')
if not os.path.isdir(d):
    d = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data', 'sdk_storage', 'log')
print('dir', d, os.path.isdir(d))
files = sorted(glob.glob(os.path.join(d, '*.log')), key=lambda f: -os.path.getsize(f))
print('files:', [(os.path.basename(f), os.path.getsize(f)) for f in files])
kws = ['11708006528770', '空闲自学', '动脑轮询', 'DSH派单队列轮询', 'cron_job']
for f in files[:3]:
    raw = open(f, 'rb').read()
    for kw in kws:
        b = kw.encode('utf-8')
        n = raw.count(b)
        print('%s : %s x%d' % (os.path.basename(f), kw, n))
        if n:
            m = re.search(re.escape(b), raw)
            s = max(0, m.start() - 400)
            e = min(len(raw), m.end() + 800)
            print('   ...', raw[s:e].decode('utf-8', errors='replace').replace('\n', ' \\n ')[:1200])
