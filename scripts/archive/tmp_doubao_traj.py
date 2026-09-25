import os, json, re

p = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data', 'Default', '.doubao', 'agent_mode', 'workspace', '.sessions', '38439637558210306', 'agents', 'm_0cwE9MiiLFk', 'system', 'trajectory.jsonl')
print('exists', os.path.exists(p), os.path.getsize(p))
txt = open(p, encoding='utf-8', errors='replace').read()
for kw in ('动脑轮询', '空闲自学'):
    for m in re.finditer(kw, txt):
        s = max(0, m.start() - 2500)
        e = min(len(txt), m.end() + 2500)
        print('\n########## %s @%d ##########' % (kw, m.start()))
        print(txt[s:e].replace('\\n', '\n'))
