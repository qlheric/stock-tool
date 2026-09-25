# -*- coding: utf-8 -*-
"""查 WB 轮询 automation 的 prompt 是否含第④句（自学）"""
import os
import sqlite3

db = os.path.expanduser(r'~\.workbuddy\workbuddy.db')
con = sqlite3.connect(db)
cur = con.cursor()
for aid in ('a8482a0e', '8a284f93'):
    cur.execute("SELECT id, name, prompt FROM automations WHERE id LIKE ?", (aid + '%',))
    r = cur.fetchone()
    if r:
        p = r[2] or ''
        print('===', r[1], '=== prompt 长度', len(p))
        for kw in ('自学', '能力缺口', '空闲', '改进项', '协作', '派单'):
            print(f'  含「{kw}」: {kw in p}')
        idx = p.find('自学')
        if idx >= 0:
            print('  ...自学段:', p[max(0, idx - 120):idx + 160].replace('\n', ' '))
con.close()
