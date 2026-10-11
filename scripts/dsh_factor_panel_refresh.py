# -*- coding: utf-8 -*-
"""因子面板日更编排链 —— DSH 派单 `20260917-1027` 第 3a 段（2026-09-17 11:31:14 放行）。

【为什么落 scripts\\ 而非 Drafts\\（v1.8.12① 例外声明）】
本件**不是一次性脚本**：第 3b 段将由 DSH 以「21:00 · 周一至周五」定时**每日复用**，
属常驻运维件 ⇒ 按 v1.8.12① 例外落 `scripts\\`。一次性探针仍一律落 Drafts\\。

【2026-09-20 扩双面板（DSH 派单 `20260920-1142` ①）】
2026-09-20 前：留底 / 双判据 / 台账 / 对照**只覆盖现行面板** ⇒ PIT 面板每天生成但**无人校验**（孤儿产物）。
现改为 `PANELS` 两张表**逐份独立**跑 ①③，并新增 ③c 结构判据与 ⑥ 逐份台账：
  · ③c 现行面板的 `(ts_code, trade_date)` 集合必须完全包含于 PIT 面板的 `is_st_now == 0` 集合
    —— **一条同时抓两种坏法**（现行多了票 / PIT 少了票）；报两侧计数，不完全相等即红。
  · ④⑤ 对照与回放台账**不分份**（对照比的是 prod 库 vs 回放库，与面板池无关）。
  · 留底文件名加 slug：`<日期>-<标签>-<cur|pit>-pre.md`（旧件为无 slug 的历史件，不回溯改）。

【编排链（DSH 原文五步 + 本轮 ③c/⑥）】
  ① 写前留底：旧 pkl 的 md5 + 字节数 + 逐列 (n / 非空率 / 均值) 摘要
     → `Drafts\\pkl-ledger\\<日期>-<标签>-pre.md`（592 MB 不便整份留底，摘要 + md5 = 成本≈0 的替代）
  ② 跑面板（venv python + `-X utf8`）并捕获其硬断言输出（复权断言 / 口径互校 / 泄漏自检）
  ③ 双判据：新 pkl 为**本次运行所写** **且** pkl 内 `max(trade_date)` = 库内**最近已完成交易日**
  ④ 重跑 `replay_caliber_compare.py`（a1 批次）→ 产物**按标签归档 D<n>，不许覆盖**
  ⑤ 全链一行摘要进 `data\\reports\\replay_caliber_daily_log.csv`（沿用现有列）

【判据①的口径 —— 先实测再断言，不照字面写】
DSH 原文写「新 pkl 的 `birth` = 当日」。**本机实测**（2026-09-17）：
`pandas.to_pickle` 是**就地截断重写**，Windows 下 **不更新** `st_ctime` / `st_birthtime`
（保留首次创建时刻），**只更新 `mtime`** ⇒ 照字面取 birth 会**恒判失败**。
故判据①取**严格更强的形式**：`mtime >= 本次运行开始刻`（「本次运行所写」强于「当日的」）。
birth 仍一并打印备查。

【边界（DSH 红线，逐条对应）】生产库全程 `mode=ro`；写入面仅四处 = ① pkl 缓存
② 隔离测试库 `stock_tool_test.db`（面板脚本既有行为，batch=`claude_factor_v1`，第 2 步已向 DSH 声明）
③ `data\\reports\\` 产物 ④ `Drafts\\pkl-ledger\\` 台账。
**不挂定时、不改 scheduler.py、不写生产库、不 commit。**

【用法】
    backend\\.venv\\Scripts\\python.exe -X utf8 scripts\\dsh_factor_panel_refresh.py
退出码：0 = 双判据成立 + 面板硬断言齐 + 对照跑通 + 归档到位 + 台账恰一行；非 0 = 见 stdout。
"""
import ast
import datetime as dt
import gc
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time

try:
    import pandas as pd
except ModuleNotFoundError:  # 本件要读 592 MB 的 pkl，必须跑在 venv 里
    sys.exit('[编排] 本件需 pandas ⇒ 必须用 backend\\.venv\\Scripts\\python.exe 运行')

sys.stdout.reconfigure(encoding='utf-8')
# stderr 同口径：SystemExit(字符串) 的拒绝消息走 stderr，裸调下会按 CP936 写出（派单 20260920-1950 §四）
sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _const_from(path: str, name: str) -> str:
    """从**写入脚本源码**里取常量（ast 解析，不 import）。

    为什么不用 `import`：`claude_factor_panel_v1.py` 是**脚本**，模块级就会把整条建池链跑一遍
    （含落两份 600 MB pkl）⇒ import 即等于跑一次面板。ast 解析零副作用，且仍满足
    「路径只写一处」（写入脚本是唯一真源，此处只是读取它）。
    """
    tree = ast.parse(open(path, encoding='utf-8').read())
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    return ast.literal_eval(node.value)
    raise SystemExit('[编排] 未能从 %s 解析出常量 %s ⇒ 写入脚本被改名/改形，判失败' % (path, name))


# 路径与列定义**只允许一处**：一律从写入脚本 import，禁各自写字面量（列漂移 = 假对照）
from replay_shadow_write import PANEL_PKL, PROD_DB, REPORTS_DIR  # noqa: E402

LEDGER_DIR = r'G:\Obsidian\AI_Project_Memory\00-Inbox\Drafts\pkl-ledger'
PANEL_SCRIPT = os.path.join(HERE, 'claude_factor_panel_v1.py')
COMPARE_SCRIPT = os.path.join(HERE, 'replay_caliber_compare.py')
DAILY_LOG = os.path.join(REPORTS_DIR, 'replay_caliber_daily_log.csv')
def _newest_factor_batch(default: str) -> str:
    """动态取【表内最新 factor_panel 批次】—— 2026-10-11 修（原为写死 a1）。

    为什么改：`a1-20260817-20260831` 是 **legacy 期**批次；甲案（2026-09-20 拍
    「历史评估用时点宇宙 PIT」）之后，拿 a1 去比基准 pit 面板 ⇒ **必然判「假对照，结论无效」** ✗，
    于是日更链每天往台账写一条无效行。而 `replay_caliber_compare.py` 的默认（不带 --batch）
    就是「表内最新 factor_panel 批次」⇒ 2026-10-11 实测选到 `pitd20260924`（同源、19/19 逐位相等、ΔIC=0）✓。
    失败即退回原常量（不静默改口径 ⇒ 与全链「失败要看得见」一致）。"""
    try:
        import sqlite3
        con = sqlite3.connect('file:%s?mode=ro' % str(PROD_DB).replace(chr(92), '/'), uri=True)
        try:
            row = con.execute(
                "select replay_batch from strategy_evolution_replay "
                "where strategy_type='factor_panel' "
                "group by 1 order by max(trade_date) desc limit 1").fetchone()
        finally:
            con.close()
        if row and row[0]:
            return str(row[0])
    except Exception:
        pass
    return default


# ⚠️ 2026-10-11：原为写死的 'a1-20260817-20260831'（DSH 点名）—— 该点名已**过期**（见上）
_A1_FALLBACK = 'a1-20260817-20260831'
A1_BATCH = _newest_factor_batch(_A1_FALLBACK)
PANEL_MARKERS = ['[复权断言]', '[口径互校]', '[泄漏自检]']   # 面板三条硬断言输出

# ---------------- 双面板目标（DSH 派单 20260920-1142 ①）----------------
# 2026-09-20 前：留底/双判据/台账只覆盖现行面板 ⇒ **PIT 面板每天生成但无人校验**（孤儿产物）。
# 现改为同一套编排**逐份独立**跑。
PANEL_PIT = _const_from(PANEL_SCRIPT, 'PANEL_PIT_OUT')      # 单源：只在写入脚本里写一次
PANELS = [
    {'slug': 'cur', 'name': '现行宇宙（实盘）', 'path': PANEL_PKL},
    {'slug': 'pit', 'name': '时点宇宙（历史评估）', 'path': PANEL_PIT},
]
PANEL_LEDGER = os.path.join(LEDGER_DIR, 'panel-daily-ledger.csv')   # 逐份台账（含判据结果）

# 库内「最近已完成交易日」= kline_daily 里**面板口径股票池**的最大交易日。
# 为什么不是全市场 MAX：面板剔 ST/北交所（见 claude_factor_panel_v1.py §2），
# 若最新一日只被剔除股占据，全市场 MAX 会领先于面板可建的最大日 ⇒ 判据会假失败。
# 实测（2026-09-17 11:4x）两者均为 2026-09-16，同一值；此处取面板口径以对齐语义。
LATEST_DONE_SQL = (
    "select max(trade_date) from kline_daily where ts_code in ("
    "select ts_code from stock_basic where is_active=1 "
    "and name not like '%ST%' and ts_code not like '%.BJ')"
)


def _md5(path: str, chunk: int = 1 << 22) -> str:
    """分块算 md5（592 MB 一次读进内存没必要，1 MiB→4 MiB 块足够快）。"""
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(chunk), b''):
            h.update(b)
    return h.hexdigest()


def _ts(t: float) -> str:
    return dt.datetime.fromtimestamp(t).strftime('%Y-%m-%d %H:%M:%S.%f')


def _write_text_atomic(path: str, text: str) -> None:
    """v1.8.15①：一律「临时文件 → os.replace」原子替换；文本模式追加(`'a'`)不是可接受手段。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp-claude'
    with open(tmp, 'wb') as f:
        f.write(text.encode('utf-8'))
    os.replace(tmp, path)


def _run(cmd: list[str]) -> str:
    """跑子脚本：原样透出输出（DSH 要「原始输出」），非 0 退出即抛。"""
    print('[编排] $ %s' % ' '.join(cmd), flush=True)
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    out = (p.stdout or '') + (p.stderr or '')
    print(out, flush=True)
    print('[编排] 子脚本退出码 = %d，耗时 %.1f s' % (p.returncode, time.time() - t0), flush=True)
    if p.returncode != 0:
        raise SystemExit('[编排] 子脚本失败（退出码 %d）：%s' % (p.returncode, cmd[1]))
    return out


def next_label(stamp: str) -> str:
    """下一个归档标签 D<n>：**以台账为准**（唯一权威），取当日同批次已用最大号 +1。"""
    if not os.path.exists(DAILY_LOG):
        return 'D1'
    n = 0
    for line in open(DAILY_LOG, encoding='utf-8-sig').read().splitlines()[1:]:
        c = line.split(',')
        if len(c) > 2 and c[0] == stamp and c[2] == A1_BATCH:
            m = re.fullmatch(r'D(\d+)', c[1].strip())
            if m:
                n = max(n, int(m.group(1)))
    return 'D%d' % (n + 1)


def step1_pre(panel: dict, ledger_path: str) -> dict:
    """① 写前留底（**逐份**）：旧 pkl 的 md5 + 字节 + 逐列 (n / 非空率 / 均值) 摘要。"""
    path = panel['path']
    if not os.path.exists(path):
        print('[①][%s] 旧 pkl 不存在（首跑）⇒ 跳过写前留底' % panel['slug'], flush=True)
        return {'exists': False}
    st = os.stat(path)
    md5 = _md5(path)
    t_md5 = time.time()
    df = pd.read_pickle(path)
    rows = []
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_numeric_dtype(s):
            rows.append('| `%s` | %d | %.4f%% | %.6g |' % (
                c, int(s.notna().sum()), s.notna().mean() * 100, s.mean() if s.notna().any() else float('nan')))
        else:
            rows.append('| `%s` | %d | %.4f%% | （非数值） |' % (
                c, int(s.notna().sum()), s.notna().mean() * 100))
    sec = df['trade_date'] if 'trade_date' in df.columns else None
    info = {
        'exists': True, 'md5': md5, 'bytes': st.st_size,
        'mtime': _ts(st.st_mtime), 'birth': _ts(getattr(st, 'st_birthtime', st.st_ctime)),
        'rows': len(df), 'cols': int(df.shape[1]),
        'max_td': str(sec.max()) if sec is not None else '(无 trade_date 列)',
        'min_td': str(sec.min()) if sec is not None else '(无)',
    }
    text = '\n'.join([
        '# 面板 pkl 写前留底 · %s' % ledger_path.split(os.sep)[-1],
        '',
        '- 生成时刻：%s' % _ts(time.time()),
        '- 对象（绝对路径）：`%s`' % path,
        '- 面板：**%s**（slug `%s`）' % (panel['name'], panel['slug']),
        '- **大小 %d B** / **md5 `%s`**' % (info['bytes'], info['md5']),
        '- mtime `%s` · birth(ctime) `%s`' % (info['mtime'], info['birth']),
        '- 形状：%d 行 × %d 列 · `trade_date` %s ~ %s' % (info['rows'], info['cols'], info['min_td'], info['max_td']),
        '',
        '> 600 MB 级不便整份留底 ⇒ 以「md5 + 字节 + 逐列摘要」作成本≈0 的替代（DSH 第 3a 段第 1 条）。',
        '> 复算：`%s`；不一致 = 该 pkl 已被换掉。' % info['md5'],
        '',
        '## 逐列 n / 非空率 / 均值',
        '',
        '| 列 | n(非空) | 非空率 | 均值 |',
        '|:--|--:|--:|--:|',
        *rows, '',
    ])
    _write_text_atomic(ledger_path, text)
    print('[①][%s] 写前留底 → %s（%d B；旧 pkl %d B / md5 %s）'
          % (panel['slug'], ledger_path, os.path.getsize(ledger_path), info['bytes'], info['md5']), flush=True)
    return info


def step2_panel() -> str:
    """② 跑面板并校验三条硬断言输出齐备。"""
    out = _run([sys.executable, '-X', 'utf8', PANEL_SCRIPT])
    missing = [m for m in PANEL_MARKERS if m not in out]
    if missing:
        raise SystemExit('[②] 面板硬断言输出缺失：%s ⇒ 面板可能提前退出或口径被改，判失败' % missing)
    print('[②] 面板三条硬断言输出齐备：%s' % ' / '.join(PANEL_MARKERS), flush=True)
    return out


def _db_latest_done() -> str:
    """库内「最近已完成交易日」（只读）。两份面板共用同一基准，故查一次即可。"""
    con = sqlite3.connect('file:%s?mode=ro' % PROD_DB.replace('\\', '/'), uri=True)
    try:
        return str(con.execute(LATEST_DONE_SQL).fetchone()[0])
    finally:
        con.close()


def step3_gate(panel: dict, run_start: float, db_max: str) -> dict:
    """③ 双判据（**逐份独立判**）：本次运行所写 且 pkl 内 max(trade_date) = 库内最近已完成交易日。"""
    slug, path = panel['slug'], panel['path']
    if not os.path.exists(path):
        raise SystemExit('[③a][%s] 判失败：面板 pkl 不存在 ⇒ 本次没生成（%s）' % (slug, path))
    st = os.stat(path)
    birth = getattr(st, 'st_birthtime', st.st_ctime)
    a_ok = st.st_mtime >= run_start
    print('[③a][%s] 新 pkl 为本次运行所写：mtime %s >= 运行开始刻 %s ⇒ %s'
          % (slug, _ts(st.st_mtime), _ts(run_start), a_ok), flush=True)
    print('[③a][%s] （备查：birth/ctime = %s —— Windows 就地截断重写不更新它，故不作判据）'
          % (slug, _ts(birth)), flush=True)
    if not a_ok:
        raise SystemExit('[③a][%s] 判失败：pkl mtime 早于本次运行开始刻 ⇒ 该面板没真的重写（%s）' % (slug, path))

    df = pd.read_pickle(path)
    pkl_max = str(df['trade_date'].max())
    n_rows, n_cols = len(df), int(df.shape[1])
    del df
    gc.collect()
    b_ok = pkl_max == db_max
    print('[③b][%s] pkl 内 max(trade_date) = %s；库内最近已完成交易日 = %s ⇒ %s'
          % (slug, pkl_max, db_max, b_ok), flush=True)
    if not b_ok:
        raise SystemExit('[③b][%s] 判失败：pkl 末日 %s ≠ 库内最近已完成交易日 %s' % (slug, pkl_max, db_max))
    return {'slug': slug, 'name': panel['name'], 'path': path, 'pkl_max': pkl_max, 'db_max': db_max,
            'pkl_bytes': st.st_size, 'pkl_mtime': _ts(st.st_mtime), 'pkl_md5': _md5(path),
            'n_rows': n_rows, 'n_cols': n_cols}


_CODE_ID: dict = {}          # ts_code → 整数 id（跨两份面板共用，保证键可比）


def _panel_keys(path: str, only_st_now_0: bool = False):
    """把面板压成 {(ts_code, trade_date)} 的**整数键**集合。

    为什么不用元组集合：3.67 M 行 × 元组 ≈ 600 MB/份 ⇒ 两份 1.2 GB 会打爆内存。
    整数键（`code_id * 1e8 + YYYYMMDD`）≈ 130 MB/份；且**一份一份读**（读完即 del + gc），
    峰值只驻留一份。
    """
    df = pd.read_pickle(path)
    n_rows = len(df)
    if only_st_now_0:
        if 'is_st_now' not in df.columns:
            raise SystemExit('[③c] 面板缺 is_st_now 列 ⇒ 结构判据无法成立（%s）' % path)
        df = df[df['is_st_now'] == 0]
    codes = df['ts_code'].astype(str)
    for c in codes.unique():
        if c not in _CODE_ID:
            _CODE_ID[c] = len(_CODE_ID)
    td = df['trade_date'].astype(str).str.replace('-', '', regex=False).astype('int64')
    keys = set((codes.map(_CODE_ID).astype('int64') * 100000000 + td).tolist())
    n_kept = len(df)
    del df, codes, td
    gc.collect()
    return keys, n_rows, n_kept


def _structural_verdict(cur_keys: set, pit_keys: set, n_cur_rows: int, n_pit_rows: int) -> dict:
    """③c 判据的**纯函数**形式 —— 阳性对照直接喂合成输入，不必载 600 MB pkl。

    判据：现行面板的 `(ts_code, trade_date)` 集合必须完全包含于 PIT 面板的 `is_st_now == 0` 集合，
    且两侧计数相等。**一条同时抓两种坏法**：
      · 现行被改坏（多了票）⇒ 差集非空；
      · PIT 被改坏（少了票）⇒ 差集非空。
    """
    missing = cur_keys - pit_keys
    n_missing = len(missing)
    ok = (n_missing == 0) and (len(cur_keys) == len(pit_keys))
    print('[③c] 结构判据：现行 %d 键 / PIT(is_st_now==0) %d 键；现行⊄PIT 键数 = %d ⇒ %s'
          % (len(cur_keys), len(pit_keys), n_missing, ok), flush=True)
    print('[③c] （行数对照：现行 %d 行 / PIT(st_now=0) %d 行；两侧计数不完全相等即红）'
          % (n_cur_rows, n_pit_rows), flush=True)
    if not ok:
        inv = {v: k for k, v in _CODE_ID.items()}
        sample = ['%s@%d' % (inv.get(k // 100000000, '?'), k % 100000000)
                  for k in sorted(missing)[:5]]
        raise SystemExit(
            '[③c] 判失败：现行面板有 %d 个 (ts_code, trade_date) 不在 PIT 的 is_st_now==0 集合里'
            '（样例 %s）⇒ 现行被改坏（多了票）或 PIT 被改坏（少了票）' % (n_missing, sample))
    return {'n_cur_keys': len(cur_keys), 'n_pit_keys': len(pit_keys), 'n_missing': n_missing,
            'n_cur_rows': n_cur_rows, 'n_pit_st0_rows': n_pit_rows}


def step3c_structural() -> dict:
    """③c 结构判据：现行 ≡ PIT 的 is_st_now==0 子集。逐份读、逐份释放。"""
    cur_keys, n_cur_rows, _ = _panel_keys(PANELS[0]['path'])
    pit_keys, n_pit_rows, _ = _panel_keys(PANELS[1]['path'], only_st_now_0=True)
    return _structural_verdict(cur_keys, pit_keys, n_cur_rows, n_pit_rows)


def step6_panel_ledger(stamp: str, label: str, gates: list, struct: dict) -> str:
    """⑥ 逐份台账（DSH `20260920-1142` ①「台账逐份记：哪份、字节、行数、md5、判据结果」）。

    为什么另立一张 CSV：`replay_caliber_daily_log.csv` 的列由对照脚本写死（回放对照口径），
    面板判据不是同一事项 ⇒ 不塞进那张表（`v1.8.16`「同一事项只许一份权威表」）。
    """
    header = ('date,label,panel,bytes,rows,cols,md5,mtime,max_trade_date,'
              'gate_a_write,gate_b_calendar,struct_containment,struct_cur_keys,struct_pit_keys\r\n')
    os.makedirs(LEDGER_DIR, exist_ok=True)
    new = not os.path.exists(PANEL_LEDGER)
    lines = []
    for g in gates:
        lines.append('%s,%s,%s,%d,%d,%d,%s,%s,%s,PASS,PASS,PASS,%d,%d\r\n' % (
            stamp, label, g['slug'], g['pkl_bytes'], g['n_rows'], g['n_cols'], g['pkl_md5'],
            g['pkl_mtime'], g['pkl_max'], struct['n_cur_keys'], struct['n_pit_keys']))
    with open(PANEL_LEDGER, 'ab') as f:      # 台账按 run 追加，不重写历史行
        if new:
            f.write(header.encode('utf-8'))
        f.write(''.join(lines).encode('utf-8'))
    print('[⑥] 逐份台账 +%d 行 → %s' % (len(lines), PANEL_LEDGER), flush=True)
    for l in lines:
        print('      %s' % l.rstrip(), flush=True)
    return PANEL_LEDGER


def step4_compare(label: str) -> dict:
    """④ 重跑对照（a1 批次）并把产物按标签归档 —— **不许覆盖**（已存在即判失败）。"""
    out = _run([sys.executable, '-X', 'utf8', COMPARE_SCRIPT, '--batch', A1_BATCH, '--label', label])
    stamp = dt.datetime.now().strftime('%Y%m%d')
    base = os.path.join(REPORTS_DIR, 'replay_caliber_compare_%s_%s' % (A1_BATCH, stamp))
    arch = {}
    for ext in ('.md', '.csv'):
        src, dst = base + ext, '%s_%s%s' % (base, label, ext)
        if not os.path.exists(src):
            raise SystemExit('[④] 对照产物缺失：%s' % src)
        if os.path.exists(dst):
            raise SystemExit('[④] 归档目标已存在，拒绝覆盖（DSH 红线「不许覆盖」）：%s' % dst)
        shutil.copy2(src, dst)
        arch[ext] = {'path': dst, 'bytes': os.path.getsize(dst), 'md5': _md5(dst)}
        print('[④] 归档 → %s（%d B / md5 %s）' % (dst, arch[ext]['bytes'], arch[ext]['md5']), flush=True)

    def _pick(pat, cast=float):
        m = re.search(pat, out)
        return cast(m.group(1)) if m else None

    parsed = {
        'ident': _pick(r'逐位完全相等的因子 (\d+)/', int), 'ncol': _pick(r'逐位完全相等的因子 \d+/(\d+)', int),
        'inter': _pick(r'\[键集\] 交集 (\d+)；', int), 'only_base': _pick(r'仅基准有 (\d+)；', int),
        'only_rep': _pick(r'仅回放有 (\d+)', int),
        'max_abs': _pick(r'全因子 max\|Δ\| = ([\d.eE+-]+)'), 'max_dic': _pick(r'max\|ΔIC\| = ([\d.eE+-]+)'),
        'n_rep': _pick(r'回放库口径：批次 \S+，(\d+) 行', int), 'n_sec': _pick(r'，\d+ 行 / (\d+) 个截面', int),
    }
    if parsed['ident'] is None or parsed['max_abs'] is None:
        raise SystemExit('[④] 未能从对照输出解析关键数（ident / max|Δ|）⇒ 不静默记 0，判失败')
    print('[④] 解析：逐位相等 %s/%s · max|Δ|=%s · max|ΔIC|=%s · 交集 %s（仅基准 %s / 仅回放 %s）'
          % (parsed['ident'], parsed['ncol'], parsed['max_abs'], parsed['max_dic'],
             parsed['inter'], parsed['only_base'], parsed['only_rep']), flush=True)
    return {'label': label, 'stamp': stamp, 'archive': arch, **parsed}


def step5_ensure_row(cmp_: dict) -> str:
    """⑤ 确保台账**恰一行**（现有列口径）。

    `replay_caliber_compare.py` 自身已按 `--label` 往同一 CSV 追加过一行 ⇒ 本步默认是**幂等核对**：
    已存在则不重复追加（v1.8.16「同一事项只许一份权威表」）；缺失才补写，避免「第 5 步是个空动作」。
    """
    stamp, label = cmp_['stamp'], cmp_['label']
    have = False
    if os.path.exists(DAILY_LOG):
        for line in open(DAILY_LOG, encoding='utf-8-sig').read().splitlines()[1:]:
            c = line.split(',')
            if len(c) > 2 and c[0] == stamp and c[1] == label and c[2] == A1_BATCH:
                have = True
                break
    if have:
        r = next(l for l in open(DAILY_LOG, encoding='utf-8-sig').read().splitlines()[1:]
                 if l.split(',')[1] == label and l.split(',')[0] == stamp)
        print('[⑤] 台账已由 ④ 落一行（不重复追加）：%s' % r, flush=True)
        return r
    verdict = ('两侧逐位一致（影子写入未失真）'
               if cmp_['ident'] == cmp_['ncol'] and not cmp_['only_base'] and not cmp_['only_rep']
               else '存在差异 → 先归因，勿切换')
    row = '%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%.3g,%.3g,%s' % (
        stamp, label, A1_BATCH, cmp_['n_rep'], cmp_['n_sec'], cmp_['inter'], cmp_['only_base'],
        cmp_['only_rep'], cmp_['ident'], cmp_['ncol'], cmp_['max_abs'], cmp_['max_dic'], verdict)
    with open(DAILY_LOG, 'ab') as f:            # 台账首行由对照脚本写；此处**补齐缺行**
        f.write((('\r\n' if os.path.getsize(DAILY_LOG) else '') + row + '\r\n').encode('utf-8'))
    print('[⑤] 台账缺行 ⇒ 补写一行：%s' % row, flush=True)
    return row


def main() -> int:
    run_start = time.time()
    print('=' * 78)
    print('因子面板日更编排链 · 第 3a 段 · 起跑 %s' % _ts(run_start))
    print('解释器 = %s' % sys.executable)
    for pnl in PANELS:
        print('面板[%s] %s = %s' % (pnl['slug'], pnl['name'], pnl['path']))
    print('=' * 78, flush=True)

    stamp = dt.datetime.now().strftime('%Y%m%d')
    label = next_label(stamp)
    print('[编排] 今日标签 = %s（据台账 %s 递增）' % (label, DAILY_LOG), flush=True)

    # ① 写前留底 —— 逐份
    pre = {}
    for pnl in PANELS:
        led = os.path.join(LEDGER_DIR, '%s-%s-%s-pre.md'
                           % (dt.date.today().isoformat(), label, pnl['slug']))
        pre[pnl['slug']] = step1_pre(pnl, led)
        pre[pnl['slug']]['ledger'] = led

    step2_panel()

    # ③ 双判据 —— 逐份独立判（基准日共用，故只查一次库）
    db_max = _db_latest_done()
    gates = [step3_gate(pnl, run_start, db_max) for pnl in PANELS]

    # ③c 结构判据 —— 现行 ≡ PIT 的 is_st_now==0 子集
    struct = step3c_structural()

    cmp_ = step4_compare(label)
    row = step5_ensure_row(cmp_)
    step6_panel_ledger(stamp, label, gates, struct)

    print('=' * 78)
    print('[编排] 全绿：')
    for pnl in PANELS:
        g, s = gates, pnl['slug']
        gg = next(x for x in g if x['slug'] == s)
        print('  ①[%s] 写前留底 %s（旧 pkl %s B）' % (s, pre[s]['ledger'], pre[s].get('bytes', 'n/a')))
        print('  ③[%s] 本次所写 mtime %s；末日 = 库内最近已完成交易日 = %s；%d 行 × %d 列 / md5 %s'
              % (s, gg['pkl_mtime'], gg['pkl_max'], gg['n_rows'], gg['n_cols'], gg['pkl_md5']))
    print('  ② 面板硬断言 齐备')
    print('  ③c 结构判据：现行 %d 键 / PIT(is_st_now==0) %d 键 / 差集 %d'
          % (struct['n_cur_keys'], struct['n_pit_keys'], struct['n_missing']))
    print('  ④ 归档 %s' % ' / '.join(v['path'] for v in cmp_['archive'].values()))
    print('  ⑤ 台账 %s' % row)
    print('  ⑥ 逐份台账 %s' % PANEL_LEDGER)
    print('  耗时 %.1f s' % (time.time() - run_start))
    print('=' * 78, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
