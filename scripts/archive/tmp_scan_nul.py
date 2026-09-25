import re, glob, os

for p in glob.glob(r'G:\Obsidian\AI_Project_Memory\02-Agents\*\*.md'):
    raw = open(p, 'rb').read()
    n = raw.count(b'\x00')
    if n:
        print('NUL x%d  %s' % (n, p))
        for m in re.finditer(b'\x00', raw):
            i = m.start()
            print('    off %d | before: %s | after: %s' % (
                i,
                raw[max(0, i - 60):i].decode('utf-8', errors='replace').replace('\n', ' | '),
                raw[i + 1:i + 60].decode('utf-8', errors='replace').replace('\n', ' | ')))
