import os, re

p = os.path.join(os.environ['LOCALAPPDATA'], 'Doubao', 'User Data', 'Default', '.doubao', 'agent_mode', 'workspace', '.user_skills', 'doubao-stock-tool-collab', 'SKILL.md')
txt = open(p, encoding='utf-8', errors='replace').read()
print('total chars', len(txt))
for kw in ('空闲自学', '派单队列轮询', '改进项'):
    for m in re.finditer(kw, txt):
        s = max(0, m.start() - 1200)
        e = min(len(txt), m.end() + 1800)
        print('\n########## %s @%d ##########' % (kw, m.start()))
        print(txt[s:e])
