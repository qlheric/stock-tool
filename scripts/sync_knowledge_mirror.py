"""知识库双同步（§6.1 铁律）：仓库侧 ↔ Vault 侧。

- **知识库子目录**（decisions / troubleshooting / evolutions / briefs）：双向补齐，同名按 mtime 较新者覆盖。
- **`briefs` 路径映射**（2026-09-14 补）：仓库侧在 **`stock-tool\\briefs\\`**（knowledge 的上一级），
  Vault 侧在 **`knowledge\\briefs\\`** —— 两侧目录结构不同，原版按 `knowledge/briefs` 找 ⇒ 仓库侧不存在
  ⇒ **静默跳过、briefs 从未同步过**。现改为显式映射 `PAIRS`，并**目录缺失时出声报告**（不再静默）。
- **根层**（`knowledge/*.md`）：2026-09-14 立「权威源裁定」——按下面两条规则处理。

2026-09-14 修（派单 `20260914-1610-dsh-knowledge-mirror-root-gap` + 追加 `INDEX.md` 并集合并）：
    原版只扫 4 个 knowledge 子目录、**完全不覆盖根层** ⇒ `schedule.md` / `INDEX.md` 两侧各自演化、
    出现**双向漂移**（09-14 实测：`schedule.md` 仓库缺 任务18/19 行、Vault 缺 9-09 D1 顺延；
    `INDEX.md` 仓库独有 5 类条目、Vault 独有 3 类，且**两侧都漏收 18 份在盘文件**；
    而且「按 mtime 取新」在这里**失效** —— Vault mtime 更旧但内容更全）。修法：
    ① `ROOT_ONE_WAY`：**仓库为唯一权威，恒 仓库→Vault**（不比 mtime）；
    ② 其余根层文件：**只报告差异**（仅哪侧、大小），**绝不自动写** —— `INDEX.md` 两侧都在维护，
       盲写会丢内容（09-14 的坑）。
    ⇒ 根层任何自动写入都必须先在 `ROOT_ONE_WAY` 里显式登记。

用法：`backend\\.venv\\Scripts\\python.exe -X utf8 scripts\\sync_knowledge_mirror.py`
"""
import hashlib
import os
import shutil
import sys

sys.stdout.reconfigure(encoding='utf-8')
REPO = r'G:\workagent1\stock-tool\knowledge'
REPO_BRIEFS = r'G:\workagent1\stock-tool\briefs'          # 仓库侧 briefs 在 knowledge 的上一级
VAULT = r'G:\Obsidian\AI_Project_Memory\01-Projects\Active\stock-tool\knowledge'
SUBS = ['decisions', 'troubleshooting', 'evolutions']
PAIRS = [('briefs', REPO_BRIEFS, os.path.join(VAULT, 'briefs'))]
ROOT_ONE_WAY = ['schedule.md', 'INDEX.md']  # 权威源在仓库侧，恒单向覆盖 Vault（不比 mtime）

copied = []
notes = []


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        h.update(f.read())
    return h.hexdigest()


def _sync_dir(label, r_dir, v_dir):
    """双向补齐一个目录对；目录缺失时出声（不静默跳过）。"""
    if not os.path.isdir(r_dir):
        notes.append('⚠️ 仓库侧目录不存在，跳过 %s：%s' % (label, r_dir))
        return
    if not os.path.isdir(v_dir):
        notes.append('⚠️ Vault 侧目录不存在，跳过 %s：%s' % (label, v_dir))
        return
    r_files = {f for f in os.listdir(r_dir) if f.endswith('.md')}
    v_files = {f for f in os.listdir(v_dir) if f.endswith('.md')}
    for f in sorted(r_files - v_files):          # 仓库 → Vault
        shutil.copy2(os.path.join(r_dir, f), os.path.join(v_dir, f))
        copied.append('repo→vault  %s/%s' % (label, f))
    for f in sorted(v_files - r_files):          # Vault → 仓库
        shutil.copy2(os.path.join(v_dir, f), os.path.join(r_dir, f))
        copied.append('vault→repo  %s/%s' % (label, f))
    for f in sorted(r_files & v_files):          # 双向都有：按 mtime 取新
        rp, vp = os.path.join(r_dir, f), os.path.join(v_dir, f)
        rt, vt = os.path.getmtime(rp), os.path.getmtime(vp)
        if abs(rt - vt) < 2:
            continue
        if rt > vt:
            shutil.copy2(rp, vp); copied.append('repo→vault(新) %s/%s' % (label, f))
        else:
            shutil.copy2(vp, rp); copied.append('vault→repo(新) %s/%s' % (label, f))


def _root_sync():
    """根层：allowlist 单向 仓库→Vault；其余只报告（不写）。返回报告行列表。"""
    rows = []
    r = {f for f in os.listdir(REPO)
         if f.endswith('.md') and os.path.isfile(os.path.join(REPO, f))}
    v = {f for f in os.listdir(VAULT)
         if f.endswith('.md') and os.path.isfile(os.path.join(VAULT, f))}
    for f in sorted(ROOT_ONE_WAY):
        rp, vp = os.path.join(REPO, f), os.path.join(VAULT, f)
        if not os.path.exists(rp):
            rows.append('⚠️ 权威源缺失：%s（仓库侧没有 ⇒ 不动 Vault）' % f)
            continue
        if os.path.exists(vp) and _sha(rp) == _sha(vp):
            rows.append('= %s 已一致（SHA256 %s…）' % (f, _sha(rp)[:12]))
            continue
        shutil.copy2(rp, vp)
        copied.append('repo→vault(根层单向) %s' % f)
        rows.append('→ %s 已按权威源覆盖 Vault（SHA256 %s…）' % (f, _sha(rp)[:12]))
    for f in sorted((r | v) - set(ROOT_ONE_WAY)):
        rp, vp = os.path.join(REPO, f), os.path.join(VAULT, f)
        if f in r and f in v:
            if _sha(rp) != _sha(vp):
                rows.append('⚠️ 仅报告·两侧内容不同：%s（仓库 %d B / Vault %d B）—— 未登记单向，需人工裁定'
                            % (f, os.path.getsize(rp), os.path.getsize(vp)))
        elif f in r:
            rows.append('⚠️ 仅报告·仅仓库侧：%s（%d B）' % (f, os.path.getsize(rp)))
        else:
            rows.append('⚠️ 仅报告·仅 Vault 侧：%s（%d B）' % (f, os.path.getsize(vp)))
    return rows


def main():
    for sub in SUBS:
        _sync_dir(sub, os.path.join(REPO, sub), os.path.join(VAULT, sub))
    for label, r_dir, v_dir in PAIRS:
        _sync_dir('%s(映射)' % label, r_dir, v_dir)

    root_rows = _root_sync()

    print('=== 双同步完成，共 %d 项自动写入 ===' % len(copied))
    for c in copied:
        print('  ', c)
    for n in notes:
        print('  ', n)

    print('\n=== 根层（knowledge/*.md · 单向名单 %s）===' % (ROOT_ONE_WAY or '无'))
    for row in root_rows:
        print('  ', row)

    print('\n=== 复验差异 ===')
    for label, r_dir, v_dir in [('decisions', os.path.join(REPO, 'decisions'), os.path.join(VAULT, 'decisions')),
                                ('troubleshooting', os.path.join(REPO, 'troubleshooting'), os.path.join(VAULT, 'troubleshooting')),
                                ('evolutions', os.path.join(REPO, 'evolutions'), os.path.join(VAULT, 'evolutions'))] + \
                               [(l, r, v) for l, r, v in PAIRS]:
        if not (os.path.isdir(r_dir) and os.path.isdir(v_dir)):
            print('  %-16s ⚠️ 一侧缺失（仓库 %s / Vault %s）' % (label, os.path.isdir(r_dir), os.path.isdir(v_dir)))
            continue
        r_files = {f for f in os.listdir(r_dir) if f.endswith('.md')}
        v_files = {f for f in os.listdir(v_dir) if f.endswith('.md')}
        only_r, only_v = r_files - v_files, v_files - r_files
        print('  %-16s 仓库 %d / Vault %d ｜ 仅仓库: %s ｜ 仅Vault: %s' % (
            label, len(r_files), len(v_files), sorted(only_r) or '—', sorted(only_v) or '—'))

    print('\n=== 判据（单向名单的 SHA256 必须相同）===')
    ok = True
    for f in ROOT_ONE_WAY:
        rp, vp = os.path.join(REPO, f), os.path.join(VAULT, f)
        if not (os.path.exists(rp) and os.path.exists(vp)):
            print('  ❌ %s 缺一侧' % f); ok = False; continue
        same = _sha(rp) == _sha(vp)
        print('  %s %s  repo == vault : %s' % ('✅' if same else '❌', f, same))
        ok = ok and same
    print('  => %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
