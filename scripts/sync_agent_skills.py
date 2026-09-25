# -*- coding: utf-8 -*-
"""员工 skill 镜像同步（live → vault，**单向**）—— 老大 2026-09-14 18:2x 拍板「A」。

口径（写死，勿改方向）：
  · **live 加载目录 = 运行时真源**（员工实际加载的就是它，如 `~/.claude/skills`、`~/.codebuddy/skills`、`~/.dsh/skills`）；
  · vault `02-Agents/<员工>/skills/` = **只读镜像**（供人审阅/检索）；
  · 同步方向**只允许 live → vault**；**绝不反向自动覆盖 live**（防旧件覆盖运行时真源）。
  · 覆盖前**先归档**（规则 12：只归档不删除）→ `<vault>/_archive/<rel 路径>.bak-<YYYYMMDD-HHMM>`；
  · 每次运行写 `<vault>/_mirror_MANIFEST.md`：真源路径 / 运行时刻 / 逐件（相对路径 · 字节 · mtime · 状态）。
  · 另列 **「存量非镜像件」**（vault 里有、live 里没有的）⇒ **只报告、不动**，交人工裁定。

由来（2026-09-14 · M2 在册 17 次）：CB-Worker 的 `stock-tool` skill 曾与 vault 侧分叉 676 B / 8 行；
DSH 自己的 live skill（96,428 B）在 vault 侧是 09-11 的旧件（6,905 B，落后 89.5 KB）；
Claude 的 `dsh-stock-tool`（17,767 B）在 vault 侧**根本没有对应件** ⇒ 账本查不到运行时真源。

用法：`<backend venv>\\python.exe -X utf8 scripts\\sync_agent_skills.py [--dry]`
退出码：0 = 正常（含"无变化"）；2 = 有文件级异常（逐件打印）。
"""
import argparse
import datetime as dt
import io
import hashlib
import os
import shutil
import sys

V = r'G:\Obsidian\AI_Project_Memory'
HOME = os.path.expanduser('~')
MAP = [
    ('claude', os.path.join(HOME, '.claude', 'skills')),
    ('cb-worker', os.path.join(HOME, '.codebuddy', 'skills')),
    ('deepseek', os.path.join(HOME, '.dsh', 'skills')),
]
TS = dt.datetime.now().strftime('%Y%m%d-%H%M')


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        h.update(f.read())
    return h.hexdigest()


def walk(root):
    out = {}
    for d, _subs, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root).replace('\\', '/')] = p
    return out


def _target_only_lines(dst, src):
    """目标（vault）侧独有、live 侧没有的**非空行**（去重去空白）—— 守卫判据。

    2026-09-15 守卫（Claude 递件 §四② + 收件巡检 16h 窗 R3 批）：镜像脚本原样「live → vault」
    覆盖时，**任何写到镜像侧的编辑都会被静默吃掉**；而 MANIFEST 只报"一致/不一致"，
    于是"一致 139"把一次丢失包装成健康。判据：**镜像体检不能只报一致，必须报"哪一侧多"。**
    """
    try:
        with io.open(dst, encoding='utf-8', errors='replace') as f:
            tgt = {l.strip() for l in f if l.strip()}
        with io.open(src, encoding='utf-8', errors='replace') as f:
            liv = {l.strip() for l in f if l.strip()}
    except Exception as exc:  # noqa: BLE001
        # ⚠️ 2026-09-15 亲踩：这里原来直接 return []，把守卫自身的 NameError 也吞了 ⇒ 守卫静默失效。
        #    "守卫的异常必须可见"，否则它就是装饰（与"没有阳性对照的 0 不得写成结论"同源）。
        print('      ⚠️ 守卫读取失败（不覆盖判定降级为普通更新）：%s: %s' % (os.path.basename(dst), exc))
        return []
    return sorted(tgt - liv)


def sync_one(agent, live_root, dry):
    vault_root = os.path.join(V, '02-Agents', agent, 'skills')
    rows, copied, updated, same, errs, leads = [], 0, 0, 0, [], []
    if not os.path.isdir(live_root):
        print('  ⚠️ %-10s live 目录不存在，跳过：%s' % (agent, live_root))
        return rows, 0, 0, 0, ['live 缺失']
    live = walk(live_root)
    for rel in sorted(live):
        src = live[rel]
        dst = os.path.join(vault_root, rel.replace('/', os.sep))
        st = '一致'
        try:
            if not os.path.exists(dst):
                st = '新增'
            elif sha(src) != sha(dst):
                _leads = _target_only_lines(dst, src)
                if _leads:
                    st = '⚠️目标侧领先'      # 目标侧领先 ⇒ 不归档、不覆盖，保留现场交人工裁定
                    leads.append((rel, _leads[:3]))
                else:
                    st = '更新'
            else:
                same += 1
                rows.append((rel, os.path.getsize(src), os.path.getmtime(src), st))
                continue
            if not dry:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if st == '更新':  # 规则 12：先归档旧件
                    arch = os.path.join(vault_root, '_archive',
                                        rel.replace('/', '__') + '.bak-' + TS)
                    os.makedirs(os.path.dirname(arch), exist_ok=True)
                    shutil.copy2(dst, arch)
                if st != '⚠️目标侧领先':   # 2026-09-15 守卫：目标侧领先者本轮不动
                    shutil.copy2(src, dst)
            copied += 1 if st == '新增' else 0
            updated += 1 if st == '更新' else 0
        except Exception as exc:  # noqa: BLE001
            errs.append('%s: %s' % (rel, exc))
            st = '异常'
        rows.append((rel, os.path.getsize(src), os.path.getmtime(src), st))

    # 存量非镜像件（vault 有、live 没有）——只报告
    extra = []
    if os.path.isdir(vault_root):
        for rel in sorted(walk(vault_root)):
            if rel.startswith('_archive/') or rel.startswith('_mirror'):
                continue
            if rel not in live:
                extra.append(rel)
    return rows, copied, updated, same, errs, extra, leads


def write_manifest(agent, live_root, vault_root, rows, extra, dry, leads=None):
    leads = leads or []
    nl = '\r\n'
    L = ['# 员工 skill 运行时镜像 · 清单（live → vault 单向 · 自动生成，勿手改）', '',
         '- **运行时真源（live）**：`%s`' % live_root,
         '- **只读镜像（本目录）**：`%s`' % vault_root,
         '- 运行时刻：`%s`%s' % (dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                                 '（**--dry 演练，未写入**）' if dry else ''),
         '- 口径：**只允许 live → vault**；覆盖前旧件归档到 `_archive/`（规则 12 只归档不删除）',
         '- 计数：镜像件 %d（新增 %d / 更新 %d / 一致 %d / **⚠️目标侧领先 %d**）· 存量非镜像件 %d'
         % (len(rows), sum(1 for r in rows if r[3] == '新增'), sum(1 for r in rows if r[3] == '更新'),
            sum(1 for r in rows if r[3] == '一致'),
            sum(1 for r in rows if r[3] == '⚠️目标侧领先'), len(extra)), '',
         '| 相对路径 | 字节 | mtime | 状态 |', '|---|---|---|---|']
    for rel, sz, mt, st in rows:
        L.append('| `%s` | %d | %s | %s |' % (rel, sz, dt.datetime.fromtimestamp(mt).strftime('%m-%d %H:%M'), st))
    L += ['', '## 存量非镜像件（vault 有、live 没有 ⇒ **只报告、未动**，待人工裁定归档/删除）', '']
    L += (['- `%s`' % e for e in extra] if extra else ['（无）'])
    L += ['', '## ⚠️ 目标侧领先（vault 有、live 没有的非空行 ⇒ **本轮未覆盖**，待人工裁定）', '']
    if leads:
        for rel, lines in leads:
            L.append('- `%s` ← 目标侧独有行（前 3 条）：%s' % (
                rel, ' ／ '.join((x[:60] + ('…' if len(x) > 60 else '')) for x in lines)))
    else:
        L.append('（无）')
    txt = nl.join(L) + nl
    p = os.path.join(vault_root, '_mirror_MANIFEST.md')
    if dry:
        print('  [dry] 将写 %s（%d 行）' % (p, len(L)))
        return
    os.makedirs(vault_root, exist_ok=True)
    with open(p, 'wb') as f:
        f.write(txt.encode('utf-8'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry', action='store_true', help='演练：只报告，不写入')
    args = ap.parse_args()
    print('=== 员工 skill 镜像同步（live → vault%s）===' % (' · DRY' if args.dry else ''))
    rc = 0
    total = {'新增': 0, '更新': 0, '一致': 0, '⚠️目标侧领先': 0}
    for agent, live_root in MAP:
        vault_root = os.path.join(V, '02-Agents', agent, 'skills')
        res = sync_one(agent, live_root, args.dry)
        rows, copied, updated, same, errs, extra, leads = res[0], res[1], res[2], res[3], res[4], res[5], res[6]
        for k in total:
            total[k] += sum(1 for r in rows if r[3] == k)
        n_lead = sum(1 for r in rows if r[3] == '⚠️目标侧领先')
        print('  %-10s live=%-40s 镜像件 %3d（新增 %d / 更新 %d / 一致 %d / ⚠️目标侧领先 %d）· 存量非镜像 %d'
              % (agent, live_root, len(rows), copied, updated, same, n_lead, len(extra)))
        for _rel, _lines in leads:
            print('      ⚠️ 目标侧领先未覆盖：%s（独有行 %d 条，如：%s）' % (_rel, len(_lines), _lines[0][:50]))
        for e in errs:
            print('      ❌', e)
            rc = 2
        write_manifest(agent, live_root, vault_root, rows, extra, args.dry, leads)
    print('  合计：新增 %d / 更新 %d / 一致 %d / ⚠️目标侧领先 %d'
          % (total['新增'], total['更新'], total['一致'], total['⚠️目标侧领先']))
    if total['⚠️目标侧领先']:
        print('  => PASS（已对齐；但有 %d 件「目标侧领先」**未覆盖**，见各 MANIFEST ⚠️ 段 —— 一致 ≠ 无丢失）'
              % total['⚠️目标侧领先'])
    else:
        print('  => %s' % ('PASS（镜像已对齐）' if rc == 0 else 'FAIL（见上）'))
    return rc


if __name__ == '__main__':
    raise SystemExit(main())
