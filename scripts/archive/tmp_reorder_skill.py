import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
p = os.path.expanduser('~/.dsh/skills/multi-ai-team-os/SKILL.md')
t = open(p, encoding='utf-8').read()

i9 = t.find('### 15.9 ')
i8 = t.find('### 15.8 ')
assert i9 != -1 and i8 != -1 and i9 < i8, (i9, i8)
# 15.9 块 = [i9, i8)；15.8 块 = [i8, 文件尾或下一个 ### 16)
block9 = t[i9:i8]
tail_start = i8
# 找 15.8 块结束（下一个 ### 开头，或在文件尾）
nxt = t.find('\n### ', i8 + 5)
end8 = nxt + 1 if nxt != -1 else len(t)
block8 = t[i8:end8]
rest = t[end8:]

new = t[:i9] + block8 + block9 + rest
open(p, 'w', encoding='utf-8').write(new)
chk = open(p, encoding='utf-8').read()
import re
print('重排后章节顺序:')
for m in re.finditer(r'^### 15\..*$', chk, re.M):
    print('  ', m.group(0)[:64])
print('长度', len(t), '->', len(chk), '| 15.8 在 15.9 前:', chk.find('### 15.8') < chk.find('### 15.9'))
