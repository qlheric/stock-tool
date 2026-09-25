import glob, os, datetime

files = []
for pat in (r'G:\Obsidian\AI_Project_Memory\00-Inbox\Dispatch-Queue\*.md',
            r'G:\Obsidian\AI_Project_Memory\02-Agents\*\config.md',
            r'G:\Obsidian\AI_Project_Memory\02-Agents\claude\CLAUDE.md',
            r'G:\Obsidian\AI_Project_Memory\AGENTS.md'):
    files += glob.glob(pat)

today = datetime.date(2026, 9, 10)
bad = 0
for p in sorted(set(files)):
    raw = open(p, 'rb').read()
    issues = []
    if raw.count(b'\x00'):
        issues.append('NUL x%d' % raw.count(b'\x00'))
    try:
        t = raw.decode('utf-8')
    except UnicodeDecodeError as e:
        issues.append('not utf-8: %s' % e)
        t = raw.decode('utf-8', errors='replace')
    if '\ufffd' in t:
        issues.append('replacement char x%d' % t.count('\ufffd'))
    m = os.path.getmtime(p)
    recent = datetime.datetime.fromtimestamp(m).date() == today
    if issues:
        bad += 1
        print('!! %s -> %s' % (p, ', '.join(issues)))
    elif recent:
        print('ok %s (mtime %s)' % (os.path.basename(p), datetime.datetime.fromtimestamp(m).strftime('%H:%M')))
print('--- scanned %d files, %d with issues ---' % (len(set(files)), bad))
