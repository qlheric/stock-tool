# -*- coding: utf-8 -*-
"""INDEX.md 覆盖体检（v2：briefs 按两侧真实根解析）。用完即删。

- 盲区 = 磁盘有、索引没提（检索找不到）
- 悬空 = 索引提了、磁盘没有（死链）
  路径口径：decisions/troubleshooting/evolutions 在 <侧>/knowledge/ 下；
  briefs 在**仓库侧 = stock-tool/briefs/**、在 **Vault 侧 = .../stock-tool/knowledge/briefs/**
"""
import io
import os
import re

REPO_KN = r'G:\workagent1\stock-tool\knowledge'
REPO_BRIEFS = r'G:\workagent1\stock-tool\briefs'
VAULT_KN = r'G:\Obsidian\AI_Project_Memory\01-Projects\Active\stock-tool\knowledge'
SUBS = ('decisions', 'troubleshooting', 'evolutions', 'briefs')


def roots(side):
    if side == 'repo':
        return {s: (REPO_BRIEFS if s == 'briefs' else os.path.join(REPO_KN, s)) for s in SUBS}
    return {s: os.path.join(VAULT_KN, s) for s in SUBS}


print('=== A. 磁盘有、索引没提（检索盲区，期望 0）===')
txt = io.open(os.path.join(REPO_KN, 'INDEX.md'), encoding='utf-8', errors='replace').read()
miss = []
for sub in SUBS:
    d = roots('repo')[sub]
    if not os.path.isdir(d):
        continue
    for f in sorted(os.listdir(d)):
        if f.endswith('.md') and f[:-3] not in txt:
            miss.append('%s/%s' % (sub, f))
for m in miss:
    print('   ', m)
print('    共 %d 件' % len(miss))

print()
print('=== B. 索引提了、磁盘没有（悬空指针，期望 0）===')
pat = re.compile(r'`(decisions|troubleshooting|evolutions|briefs)/([^`]+?)`')
bad = []
for m in pat.finditer(txt):
    sub, name = m.group(1), m.group(2)
    if not name.endswith('.md'):
        name += '.md'
    r = roots('repo')[sub]
    v = roots('vault')[sub]
    if not (os.path.exists(os.path.join(r, name)) or os.path.exists(os.path.join(v, name))):
        bad.append(m.group(0))
for x in bad:
    print('   ', x)
print('    共 %d 个' % len(bad))

b = open(os.path.join(REPO_KN, 'INDEX.md'), 'rb').read()
t = b.decode('utf-8', errors='replace')
print()
print('=== C. 合并后（仓库侧）===')
print('   %d B / 行 %d / CRLF %d / bareLF %d / 替换符 %d' % (
    len(b), len(t.splitlines()), t.count('\r\n'),
    len(re.findall(r'(?<!\r)\n', t)), t.count('\ufffd')))
