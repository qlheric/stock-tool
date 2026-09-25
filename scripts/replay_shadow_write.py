# -*- coding: utf-8 -*-
"""回放库影子写入 —— 单一批次的全生命周期（备份 / 干跑 / 写入 / 核验 / 回滚）。

派单：`20260912-0845-claude-replay-shadow-write`（回放库落地生产 · **影子写入**）
方案：`Drafts/2026-09-13-replay-to-prod-plan-claude.md` §1.2 轨道 A

== 口径（与派单写死的一致）==
- **只写回放表 `strategy_evolution_replay`**，`strategy_type='factor_panel'`，批次号 `<宇宙><…>`（见 `make_batch_name`）；
  **写入源 2026-09-20 起 = 时点 PIT 面板**（`PANEL_PKL_WRITE`），旧批次 a1–a5 来自现行面板、不带宇宙标记；
- **不碰实盘表 `strategy_evolution`**（下游 refine_skills / master_strategy 只读它，见 models/replay.py 模块注释）；
- **不切消费方**：因子工厂仍旧从 `kline_daily` 直取（本脚本只负责"把同一份面板另抄一份到回放表"）；
- 写与不写由**环境变量开关**决定，默认**关**：`REPLAY_SHADOW_WRITE=prod` 才允许真写。

== 幂等键 ==
`(trade_date, strategy_type, symbol)` —— 与表上 UNIQUE 约束 `uq_replay_date_strategy_symbol` **同构**。
写入用 `INSERT OR IGNORE`，因此**重跑同一批 = 零副作用**（不会重复、不会报错）。

== 跨批撞键的**写前**闸门（派单 `20260920-1731` §三）==
UNIQUE 键**不含 `replay_batch`** ⇒ 载荷的键若已被**别的批次**占位，`OR IGNORE` 会静默吞行。
故 `write_rows` 在**任何 `commit()` 之前**先跑 `_prewrite_key_conflict()`：交集非空 ⇒ **一行都不写**、非 0 退出。
（旧版只在写完之后才断言 ⇒ 报错时前半批已落库。那条写后断言**保留作兜底**，两者语义不同。）
**表结构与 `_assert_unique` 的判据语义均不变** —— 键不改、判据也不改。

== 分段提交（WAL 纪律）==
`backend/app/core/database.py` 设 `WAL_SIZE_LIMIT = 64 MB`；单事务插 17 万行会让 WAL 峰值超限。
故**按截面（月末截面）逐次提交**，单次约 4.9 千行 ≈ 2.4 MB（估算），峰值压在限额内。

== 用法 ==
    PYBIN=backend/.venv/Scripts/python.exe

    # ① 改前备份（SQLite 官方 .backup API，不是 copy —— WAL 下 copy 会拿到不一致快照）
    $PYBIN scripts/replay_shadow_write.py backup

    # ② 干跑：把副本/任意目标库当写入目标，跑的是与③完全相同的代码路径
    $PYBIN scripts/replay_shadow_write.py dry-run --db data/backups/<副本>.db

    # ③ 核验（读回：行数 / 截面数 / JSON 合法率 / 实盘表未动）
    $PYBIN scripts/replay_shadow_write.py verify --db data/backups/<副本>.db

    # ④ 真写生产（**必须**先由 DSH 独立批准；默认开关是关的，这里会拒跑）
    REPLAY_SHADOW_WRITE=prod $PYBIN scripts/replay_shadow_write.py commit

    # ⑤ 回滚（打印 SQL；加 --execute 才真删，且同样要求开关=prod）
    $PYBIN scripts/replay_shadow_write.py rollback --batch pit_20260930
    REPLAY_SHADOW_WRITE=prod $PYBIN scripts/replay_shadow_write.py rollback --batch pit_20260930 --execute
"""
import argparse
import datetime as dt
import itertools
import json
import os
import sqlite3
import sys

import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
# stderr 同样要 UTF-8：**所有 `[拒写]` 信息都是经 `SystemExit(msg)` 走 stderr 出去的**
# （含本单新增的冲突样例键）。只 reconfigure stdout 时，这些关键信息在管道/日志里按本机
# CP936 落盘 ⇒ 样例键变乱码、等于没打印（实测：capture_output 后 UTF-8 解出 `[��д…]`）。
sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# ---------------- 常量（路径/开关；改这里即改口径）----------------
PROD_DB = r'G:\workagent1\stock-tool\data\stock_tool.db'
TEST_DB = r'G:\workagent1\stock-tool\data\stock_tool_test.db'
BACKUP_DIR = r'G:\workagent1\stock-tool\data\backups'
REPORTS_DIR = r'G:\workagent1\stock-tool\data\reports'

# ---- 两宇宙（决策件 knowledge/decisions/2026-09-20-panel-point-in-time-universe.md §二）----
# **现行**（剔 ST + 剔北交所）= 实盘日清单口径，也是旧批次 a1–a5 的来源。
PANEL_PKL_CURRENT = r'G:\workagent1\stock-tool\data\cache\claude_factor_panel_v1.pkl'
# **时点 PIT**（只剔北交所）= 历史评估 / 回放口径。**2026-09-20 起 = 影子链写入源**
#   （派单 20260920-1209 §二.1：写入器 / 对照器 / 日增量调度器 **三件同源一次改齐**，
#    单切任一件 ⇒ 假对照或混合口径影子库 —— 见消费方清单 §二.1）。
PANEL_PKL_PIT = r'G:\workagent1\stock-tool\data\cache\claude_factor_panel_pit_v1.pkl'
# ⚠ 兼容别名：`scripts/dsh_factor_panel_refresh.py:80` 按 `PANEL_PKL` 这个名字 import。
#   那一件是**面板生产者/守卫**（消费方清单 #7），口径恒为**现行** ⇒ **本别名不得改指 PIT**
#   （改指了，刷新器的留底/双判据/台账就会对着另一份 pkl 跑去，且不报错）。
PANEL_PKL = PANEL_PKL_CURRENT
# 影子链的**唯一写入源**：build_payload 默认 & 对照脚本 `--panel` 默认值都取它。
PANEL_PKL_WRITE = PANEL_PKL_PIT

# 停写入开关：只有取值恰好为 'prod' 才允许写；未设/其它值一律拒写（= 回滚步 R0，秒级生效，无需改代码）
WRITE_SWITCH_ENV = 'REPLAY_SHADOW_WRITE'

STRATEGY_TYPE = 'factor_panel'   # 与面板脚本落测试库时用的 strategy_type 保持一致
TABLE = 'strategy_evolution_replay'
UNIQUE_SQL_FRAGMENT = 'UNIQUE (trade_date, strategy_type, symbol)'  # 幂等的前提，缺失则拒写

# 进 factor_snapshot 的因子列 —— **必须**与 scripts/claude_factor_panel_v1.py 的 fcols 逐字一致，
# 否则「回放库口径 vs kline_daily 口径」的对照是拿两套列在比，结论无效。
# 对照脚本 `replay_caliber_compare.py` 直接 import 本常量，保证全工程只有一处定义。
#
# ⚠ 键集 = 15 因子 + 4 **前向收益标签**（fwd1/fwd3/fwd5/fwd20）—— **本键集含标签，不是纯因子集合**。
#   标签是"答案"列，一并落库只为让下游一次读全；凡用本键集做 IC / 打分 / 特征工程的地方，
#   必须**显式排除 fwd***，否则等于把未来收益当因子喂进模型（前视偏差）。
#   2026-09-17 13 → 19：由派单 20260917-1027 补六键（amp20 / beta / fwd1 / fwd3 / fwd5 / fwd20），
#   动机 = `factor_snapshot` 的键集**全表必须一致**，且下游 claude_factor_backtest_v1.py 必需列
#   已含这六项（见 replay_caliber_compare.REQUIRED_DOWNSTREAM）。
FACTOR_COLS = ['turn20', 'turn60', 'relturn20', 'relturn60', 'STR20', 'ret_3', 'ret_5',
               'ivol_20', 'beta', 'vol_20', 'vol_break', 'shrink_pullback', 'amp', 'amp20',
               'amount_20', 'fwd1', 'fwd3', 'fwd5', 'fwd20']

# **纯因子子集**（15 个）= FACTOR_COLS 去掉 4 个前向收益标签。
#   任何 IC / 打分 / 特征工程 / 训练类消费方**一律用这个** —— 用 FACTOR_COLS 会把"答案"
#   当因子喂回去（fwd5 自己对自己算 IC 恒为 1.0，且是彻底的未来函数）。真源仍只有一处：
#   本常量由 FACTOR_COLS 派生，禁止另行手抄。
FACTOR_ONLY_COLS = [c for c in FACTOR_COLS if not c.startswith('fwd')]
assert len(FACTOR_ONLY_COLS) == 15, '纯因子应为 15，实际 %d' % len(FACTOR_ONLY_COLS)

# 备份后要校验行数的关键表（回放表 = 本次改动面；实盘表 = "未被触碰"的结构性证据）
CHECK_TABLES = [TABLE, 'strategy_evolution', 'kline_daily']
WAL_SIZE_LIMIT = 64 * 1024 * 1024   # 与 backend/app/core/database.py 的 WAL_SIZE_LIMIT 对齐


# ---------------- 批次命名（全工程唯一一处；另两件 import 本处，禁各自手拼）----------------
# 派单 20260920-1209 §二.2/§二.3：批次名必须**从名字就能看出宇宙**，否则未来的跨批分析会静默混合两宇宙。
# 旧账（如实登记，§二.3 要求）：旧默认前缀写着 `cfp01_`，而实物批次是 `a1-`…`a5-`，
#   **表里从来没有出现过任何 `cfp01_` 批次** —— 名字与实际来源脱钩正是本单要修的缺陷。
#   旧批次**不回溯改名**（§二.2「不回溯」）：a1–a5 的名字里没有宇宙证据，由 `batch_universe()` 归为 'legacy'。
UNIVERSE_TAG = {os.path.normcase(PANEL_PKL_PIT): 'pit',
                os.path.normcase(PANEL_PKL_CURRENT): 'cur'}
UNIVERSE_LABEL = {'pit': '时点宇宙 PIT（只剔北交所 · 当时的成分）',
                  'cur': '现行宇宙（剔 ST + 剔北交所 · 今天的成分)',
                  'legacy': '旧批次（无宇宙标记 · 实测来源=现行宇宙）'}


def _d(s: str) -> str:
    return str(s).replace('-', '')


def panel_universe(panel_path: str) -> str:
    """面板路径 → 宇宙标识。**从写入源本身派生** ⇒ 「批次名 ≠ 源宇宙」在命名期就不可表达。"""
    tag = UNIVERSE_TAG.get(os.path.normcase(os.path.abspath(panel_path)))
    if tag is None:
        raise SystemExit('[拒写] 未知面板（不在宇宙白名单内）：%s\n         白名单：%s'
                         % (panel_path, ' / '.join(sorted(UNIVERSE_TAG))))
    return tag


def make_batch_name(panel_path: str, kind: str, lo: str, hi: str | None = None) -> str:
    """批次名生成器（唯一一处）。`VARCHAR(20)` 硬上限在函数内断言，超长即拒。

    kind='month' → `<u>_<最新截面YYYYMMDD>`       ex. pit_20260930
    kind='range' → `<u><起YYYYMMDD>-<止YYYYMMDD>`  ex. pit20260817-20260831
    kind='daily' → `<u>d<YYYYMMDD>`（日增量单截面）ex. pitd20260911
    """
    u = panel_universe(panel_path)
    if kind == 'month':
        name = '%s_%s' % (u, _d(lo))
    elif kind == 'range':
        name = '%s%s-%s' % (u, _d(lo), _d(hi or lo))
    elif kind == 'daily':
        name = '%sd%s' % (u, _d(lo))
    else:
        raise SystemExit('[拒写] 未知批次形态：%s' % kind)
    if len(name) > 20:
        raise SystemExit('[拒写] 批次号 %s 超 VARCHAR(20)（%d 字符）' % (name, len(name)))
    return name


def batch_universe(batch: str) -> str:
    """批次名 → 宇宙**推定**（对照脚本用它报出「这一批是哪个宇宙」）。无标记的旧批次 = 'legacy'。"""
    for tag in sorted(set(UNIVERSE_TAG.values())):
        if batch.startswith(tag):
            return tag
    return 'legacy'


# ---------------- 通用小工具 ----------------
def _now() -> str:
    """本地时间戳，格式与 replay_service._now() / 模型默认值一致（不用 SQLite 的 UTC datetime('now')）。"""
    return dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _ro(path: str) -> sqlite3.Connection:
    """只读连接（URI mode=ro）—— 核验/统计一律走它，杜绝误写。"""
    return sqlite3.connect('file:%s?mode=ro' % path, uri=True)


def _counts(path: str, tables=None) -> dict:
    con = _ro(path)
    try:
        out = {}
        for t in (tables or CHECK_TABLES):
            try:
                out[t] = con.execute('select count(*) from %s' % t).fetchone()[0]
            except sqlite3.Error as e:
                out[t] = 'ERR:%s' % e
        return out
    finally:
        con.close()


def _human(n) -> str:
    return '%.2f MB' % (n / 1e6) if isinstance(n, int) else str(n)


def _assert_unique(con: sqlite3.Connection) -> None:
    """幂等硬前置：表上必须有 (trade_date, strategy_type, symbol) 的 UNIQUE 约束。

    缺了它，`INSERT OR IGNORE` 退化成 `INSERT` → 重跑会灌重复行。宁可拒写也不写脏。
    """
    row = con.execute("select sql from sqlite_master where name=?", (TABLE,)).fetchone()
    if row is None:
        raise SystemExit('[拒写] 目标库没有 %s 表' % TABLE)
    if UNIQUE_SQL_FRAGMENT not in (row[0] or ''):
        raise SystemExit('[拒写] %s 缺 UNIQUE%s 约束 → INSERT OR IGNORE 不幂等，停止' % (TABLE, UNIQUE_SQL_FRAGMENT))


# ---------------- 载荷构建（选择口径与面板脚本逐字一致）----------------
def build_payload(panel: pd.DataFrame | None = None, verbose: bool = True,
                  date_from: str | None = None, date_to: str | None = None,
                  batch: str | None = None,
                  panel_path: str | None = None) -> tuple[list[tuple], str]:
    """从面板 pkl 构建待写行，返回 (rows, batch)。

    **默认口径（不传 date_from/date_to）** 复刻 `scripts/claude_factor_panel_v1.py` 落库块的三行：
        ok = hist_days >= 60 → 剔除 fwd5 为空的尾部 → 每 ym 只取最后一个交易日（月末截面）。
    该口径已被实测复核：产出 **170,421 行 / 35 个截面**，与测试库 `claude_factor_v1` 批次逐位吻合
    （见 `dry-run` 的自校验断言）。

    **区间口径（传 date_from / date_to）**：只改「取哪些截面」这一步 —— 仍沿用同两条行级过滤
    （`hist_days >= 60` + `fwd5.notna()`），但**不做月末去重**，保留区间内**全部交易日**（日频）。
    用途：`20260917-0925` 单的 A1 影子写分两步走「先小段后全量」，小段（11 个交易日）走本口径。
    两条行级过滤必须沿用 —— 换过滤条件等于换样本口径，写进同一张表后无法与月末批次对照。

    `panel_path` 默认 `PANEL_PKL_WRITE` = **时点 PIT**（2026-09-20 切换后）。批次名由它派生 ⇒ 名字自带宇宙。
    """
    panel_path = panel_path or PANEL_PKL_WRITE
    if panel is None:
        panel = pd.read_pickle(panel_path)
    ok = panel['hist_days'] >= 60
    sel = panel[ok & panel['fwd5'].notna()]

    if date_from or date_to:
        # 日频区间：行级过滤同上，仅去掉月末去重
        lo = date_from or sel['trade_date'].min()
        hi = date_to or sel['trade_date'].max()
        snap = sel[(sel['trade_date'] >= lo) & (sel['trade_date'] <= hi)]
        if snap.empty:
            raise SystemExit('[拒写] 区间 %s ~ %s 在面板里没有任何可用行' % (lo, hi))
        if batch is None:
            # 默认批次号 <宇宙><起>-<止>（旧形 a1-20260817-20260831 无宇宙标记，已废）
            batch = make_batch_name(panel_path, 'range', lo, hi)
    else:
        last = sel.groupby('ym')['trade_date'].max()
        snap = sel[sel.set_index('ym').index.map(last).values == sel['trade_date'].values]
        # 批次号由**数据本身**决定（载荷里最新的截面日）→ 同一份 pkl 重跑得到同一个批次号，配合 OR IGNORE 即天然幂等
        batch = batch or make_batch_name(panel_path, 'month', str(snap['trade_date'].max()))
    if len(batch) > 20:
        raise SystemExit('[拒写] 批次号 %s 超 VARCHAR(20)' % batch)

    created = _now()
    rows = []
    for r in snap.itertuples():
        # 用 json.dumps 而不是手拼字符串：手拼那一版有引号/分隔符 bug（面板脚本 :235 实测 200/200 非法）。
        # 直接序列化 Python float，走的是最短往返表示 → 数值零精度损失（便于对照时断言「逐位相等」）。
        snap_json = json.dumps(
            {c: (None if pd.isna(getattr(r, c)) else float(getattr(r, c))) for c in FACTOR_COLS},
            separators=(',', ':'))
        rows.append((r.trade_date, STRATEGY_TYPE, r.ts_code.split('.')[0], r.ts_code, r.ts_code,
                     batch, snap_json, created))
    if verbose:
        print('[载荷] %d 行 / %d 个截面 / %s ~ %s → 批次 %s'
              % (len(rows), snap['trade_date'].nunique(), snap['trade_date'].min(),
                 snap['trade_date'].max(), batch))
    return rows, batch


def _payload_self_check(rows: list[tuple], batch: str, expect_testdb: bool = True) -> None:
    """干跑自校验：JSON 必合法 + 行数必与测试库同批次一致（独立复现，防选择口径漂移）。

    `expect_testdb=False` 用于区间口径 —— 测试库 `claude_factor_v1` 存的是**月末批次**，
    日频区间载荷与它行数天然不等，此时那道断言不适用（改用行级过滤计数 + 区间断言，见 cmd_*）。
    """
    bad = 0
    for r in rows:
        try:
            json.loads(r[6])
        except Exception:  # noqa: BLE001
            bad += 1
    assert bad == 0, 'factor_snapshot JSON 非法 %d 行 —— 写出去也读不回来' % bad
    print('[自校验] factor_snapshot JSON 合法率 %d/%d（非法 %d）' % (len(rows) - bad, len(rows), bad))

    if not expect_testdb:
        print('[自校验] 区间口径：跳过"与测试库 claude_factor_v1 行数一致"断言（该断言仅对月末口径成立）')
        return
    if os.path.exists(TEST_DB):
        con = _ro(TEST_DB)
        n_test = con.execute(
            "select count(*) from %s where replay_batch='claude_factor_v1'" % TABLE).fetchone()[0]
        con.close()
        if n_test:
            assert len(rows) == n_test, \
                '选择口径漂移：本次载荷 %d 行 ≠ 测试库 claude_factor_v1 的 %d 行 —— 先归因再写' % (len(rows), n_test)
            print('[自校验] 行数与测试库 claude_factor_v1 批次一致（%d 行）→ 选择口径未漂移' % n_test)
    else:
        print('[自校验] 警告：测试库不存在，跳过"选择口径未漂移"的交叉验证')


def _prewrite_key_conflict(con: sqlite3.Connection, rows: list[tuple], batch: str,
                           sample: int = 10) -> None:
    """**写前闸门**（派单 `20260920-1731` §三）：任何 `commit()` 之前拒写跨批撞键。

    表上 UNIQUE 键 `(trade_date, strategy_type, symbol)` **不含 `replay_batch`** ⇒ 载荷里这些键
    若已被**别的批次**占位，`INSERT OR IGNORE` 会把对应行**静默吞掉**。旧版只在 `write_rows`
    **末尾**才发现（`_assert_no_partial_batch`），而写入是**按截面分段 commit** 的
    ⇒ 报错时**前半批已经落库**（不可逆的部分批次）。
    本闸门把检测**前移到写前**：交集非空 ⇒ **一行都不写**、非 0 退出并打印冲突样例。

    - **同批幂等复跑不算冲突**（`replay_batch = batch` 的行被 SQL 排除）—— 那是 OR IGNORE 的合法用途。
    - 与 `_assert_no_partial_batch` 分工：**本闸门 = 不产生脏状态**（事前）；
      **那条 = 兜底**（事后捕获本闸门未覆盖的情形，如写入过程中第三方并发插行）。
    - 只读查询，**不动表结构**；键集与 `UNIQUE_SQL_FRAGMENT` 同源，不另行手抄。
    """
    keys = {r[:3] for r in rows}
    if not keys:
        return
    dates = sorted({r[0] for r in rows})
    conflicts: dict = {}
    # 按日期分块查（SQLite 变量上限 999 ⇒ 取 400 留余量）；日期上有 ix_..._trade_date 索引
    for i in range(0, len(dates), 400):
        chunk = dates[i:i + 400]
        q = ('select trade_date, strategy_type, symbol, replay_batch from %s '
             'where trade_date in (%s) and (replay_batch is null or replay_batch <> ?)'
             % (TABLE, ','.join('?' * len(chunk))))
        for td, st, sym, b in con.execute(q, chunk + [batch]):
            k = (td, st, sym)
            if k in keys:                      # 求交在 Python 侧做：SQL 只负责"这批日期上的其它批次行"
                conflicts.setdefault(k, set()).add(b)
    if not conflicts:
        print('[写前闸门] 载荷去重键 %d 个（%d 个日期）∩ 库内其它批次 ⇒ **空集**，放行'
              % (len(keys), len(dates)))
        return
    batch_s = sorted({b for s in conflicts.values() for b in s})
    lines = ['[拒写·跨批撞键] 批次 %s 与库内**其它批次**撞键：交集 **%d** 个键（载荷去重键共 %d 个）'
             % (batch, len(conflicts), len(keys)),
             '  冲突批号：%s' % ' / '.join(repr(b) for b in batch_s),
             '  样例（前 %d 条，共 %d）：' % (min(sample, len(conflicts)), len(conflicts))]
    for k in sorted(conflicts)[:sample]:
        lines.append('    %s | %s | %s  ← 已属批次 %s'
                     % (k[0], k[1], k[2], ' / '.join(repr(x) for x in sorted(conflicts[k]))))
    lines.append('  原因：UNIQUE 键不含 replay_batch ⇒ 这些行会被 INSERT OR IGNORE **静默吞掉**，')
    lines.append('        产出「批次名说一个宇宙、内容大部是另一个宇宙」的部分批次。')
    lines.append('  处置：本闸门在**任何 commit 之前**中止 ⇒ 目标库**零写入**（不是"写一部分再报错"）。'
                 '先归因（错批号？该走 rollback？）再重跑。')
    raise SystemExit('\n'.join(lines))


def _assert_no_partial_batch(res: dict) -> None:
    """跨宇宙写入的**就地断言**（派单 `20260920-1516` §一 · ref `AGENTS.md v1.8.38`）。

    表上 UNIQUE 键 `(trade_date, strategy_type, symbol)` **不含 `replay_batch`** ⇒ 载荷里这些键
    若已被**别的批次**占位，`INSERT OR IGNORE` 会把对应行**静默吞掉**（旧版在此 exit 0、无异常）
    ⇒ 产出「名字说 PIT、内容大部是旧宇宙」的**部分批次**。

    唯一合法被忽略的场合 = **同批幂等复跑**（本批已完整在库：本次净增 0 行 且 库内本批行数 == 载荷去重行数）。
    其余 `ignored > 0` 一律**报错并非 0 退出**（SystemExit ⇒ 进程非 0，定时任务台账会打红）。
    """
    if res['ignored'] <= 0:
        return
    n, uniq, ins, ign, batch = res['payload'], res['uniq'], res['inserted'], res['ignored'], res['batch']
    if ins == 0 and res['before'] == uniq:
        print('[幂等复跑] 批次 %s：载荷 %d 行（去重 %d）全部已在库 ⇒ 忽略 %d 行属预期'
              % (batch, n, uniq, ign))
        return
    raise SystemExit(
        '[拒报·部分批次] 批次 %s\n'
        '  载荷行数 %d（去重 %d） · 实际插入 %d · 被忽略 %d · 差值 %d\n'
        '  原因：UNIQUE 键 (trade_date, strategy_type, symbol) **不含 replay_batch** —— '
        '被忽略的 %d 行其键已被**其它批次**占位，INSERT OR IGNORE 静默吞掉。\n'
        '  处置：本次已插入的 %d 行**留在库中未回滚**，请按 batch=%s 走 rollback 或人工归因后再重跑。'
        % (batch, n, uniq, ins, ign, ign, ign, ins, batch))


# ---------------- 写入核心（dry-run 与 commit 走同一函数，干跑才有意义）----------------
def write_rows(db_path: str, rows: list[tuple], batch: str) -> dict:
    """按截面分段提交写入。返回 {batch, before, after, inserted, sections, payload, uniq, ignored}。"""
    con = sqlite3.connect(db_path, timeout=10)
    try:
        con.execute('PRAGMA busy_timeout=5000')            # 与生产同配置，写锁争用时的等待上限
        con.execute('PRAGMA journal_size_limit=%d' % WAL_SIZE_LIMIT)  # 与生产 WAL_SIZE_LIMIT 对齐
        _assert_unique(con)
        _prewrite_key_conflict(con, rows, batch)   # ← 写前闸门：任何 commit 之前，撞键即拒写（零写入）
        cur = con.cursor()
        before = cur.execute('select count(*) from %s where replay_batch=?' % TABLE, (batch,)).fetchone()[0]

        sql = ("insert or ignore into %s "
               "(trade_date, strategy_type, symbol, ts_code, name, replay_batch, factor_snapshot, created_at) "
               "values (?, ?, ?, ?, ?, ?, ?, ?)" % TABLE)
        # ⚠ 必须先按截面排序再 groupby：载荷是按 (ts_code, trade_date) 排的，
        #   groupby 只合并**相邻**同键 → 不排序会退化成"一行一提交"（实测 170,420 个"截面"），
        #   分段提交的 WAL 纪律就形同虚设（每组 1 行，虽然也不会超限，但 counter 与意图都失真）。
        sections = 0
        for _, grp in itertools.groupby(sorted(rows, key=lambda r: r[0]), key=lambda r: r[0]):
            cur.executemany(sql, list(grp))
            con.commit()          # 分段提交：单次 ≈4.9 千行 ≈2.4 MB WAL（估算），不触碰 64 MB 上限
            sections += 1
        after = cur.execute('select count(*) from %s where replay_batch=?' % TABLE, (batch,)).fetchone()[0]
        # 忽略行口径：按**去重键**算（批次内自身重复不算"被忽略"，它本来就不该多插）——
        #   ignored = 载荷去重行数 − 本批净增行数 ⇒ 恰为 "INSERT OR IGNORE 静默吞掉"的行数。
        res = {'batch': batch, 'before': before, 'after': after, 'inserted': after - before,
               'sections': sections, 'payload': len(rows),
               'uniq': len({r[:3] for r in rows}), 'ignored': 0}
        res['ignored'] = res['uniq'] - res['inserted']
        _assert_no_partial_batch(res)   # ← 就地断言：部分批次 ⇒ 报错并非 0 退出（旧版此处静默 exit 0）
        return res
    finally:
        con.close()


# ---------------- ① 备份 ----------------
def cmd_backup(args) -> int:
    """改前备份：SQLite 官方 .backup API（页级一致性快照）。

    **不用 copy**：生产库处于 WAL 模式且服务在跑，直接 copy 主库文件会漏掉 -wal 里已提交的页，
    拿到的是不一致快照。.backup 走 SQLite 的在线备份接口，逐页拷贝并在拷贝期间保持一致视图。
    """
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S')
    dst_path = args.out or os.path.join(BACKUP_DIR, 'stock_tool_pre_replay_shadow_%s.db' % stamp)
    if os.path.exists(dst_path):
        raise SystemExit('[拒写] 备份目标已存在：%s' % dst_path)

    src = _ro(PROD_DB)
    dst = sqlite3.connect(dst_path)
    t0 = dt.datetime.now()
    last = [0]

    def _progress(status, remaining, total):
        if total and (remaining == 0 or total - remaining - last[0] >= 20000):
            last[0] = total - remaining
            print('   备份进度 %d/%d 页' % (total - remaining, total))

    try:
        src.backup(dst, pages=2000, progress=_progress, sleep=0.05)   # pages 小步 + sleep：不长时间占住读锁
    finally:
        dst.close()
        src.close()

    # 校验（派单硬要求：备份后校验大小/表行数）
    size = os.path.getsize(dst_path)
    src_counts, dst_counts = _counts(PROD_DB), _counts(dst_path)
    con = _ro(dst_path)
    integrity = con.execute('PRAGMA quick_check').fetchone()[0]
    con.close()

    print('[备份] %s' % dst_path)
    print('[备份] 文件大小 %d B = %s（源 %d B）' % (size, _human(size), os.path.getsize(PROD_DB)))
    print('[备份] quick_check = %s' % integrity)
    print('[备份] 耗时 %.1f s' % (dt.datetime.now() - t0).total_seconds())
    for t in CHECK_TABLES:
        mark = 'OK' if src_counts[t] == dst_counts[t] else '✗不一致'
        print('[备份] 行数校验 %-28s 源=%-10s 备=%s  %s' % (t, src_counts[t], dst_counts[t], mark))
        assert src_counts[t] == dst_counts[t], '备份行数不一致：%s' % t
    assert integrity == 'ok', '备份文件 quick_check 未通过：%s' % integrity
    print('[备份] 结论：快照一致，可作为改前还原点')
    return 0


# ---------------- ② 干跑 ----------------
def cmd_dry_run(args) -> int:
    """干跑：目标是副本/任意非生产库，跑的却是与真写**完全相同**的函数。"""
    target = os.path.abspath(args.db)
    if target == os.path.abspath(PROD_DB):
        raise SystemExit('[拒跑] 干跑不允许以生产库为目标（这正是本单的红线）')
    rows, batch = build_payload(date_from=args.date_from, date_to=args.date_to, batch=args.batch)
    _payload_self_check(rows, batch, expect_testdb=not (args.date_from or args.date_to))
    _assert_range(rows, args.date_from, args.date_to)
    res = write_rows(target, rows, batch)
    print('[干跑] 目标 %s' % target)
    print('[干跑] 批次 %s：写入前 %d 行 → 写入后 %d 行（新增 %d / 截面 %d）'
          % (batch, res['before'], res['after'], res['inserted'], res['sections']))
    # 幂等复跑：再写一次必须零新增
    res2 = write_rows(target, rows, batch)
    print('[干跑] 幂等复跑：新增 %d 行（应为 0）' % res2['inserted'])
    assert res2['inserted'] == 0, '复跑产生了新增行 → 幂等失效'
    return 0


# ---------------- ③ 核验 ----------------
def cmd_verify(args) -> int:
    """读回核验：行数 / 截面 / JSON 合法率 / 实盘表未动（R4 结构性证据）。"""
    db = args.db
    con = _ro(db)
    try:
        batches = con.execute(
            "select replay_batch, count(*), count(distinct trade_date), min(trade_date), max(trade_date) "
            "from %s group by 1 order by 1" % TABLE).fetchall()
        print('[核验] 库 %s' % db)
        print('[核验] %s 全表 %d 行' % (TABLE, con.execute('select count(*) from %s' % TABLE).fetchone()[0]))
        print('[核验] 按批次：')
        for b, n, nd, lo, hi in batches:
            print('   %-22s 行=%-8d 截面=%-4d %s ~ %s' % (b or '(空)', n, nd, lo, hi))

        batch = args.batch or (batches[-1][0] if batches else None)
        if batch:
            rows = con.execute(
                "select factor_snapshot from %s where replay_batch=?" % TABLE, (batch,)).fetchall()
            bad = sum(1 for (s,) in rows if not _json_ok(s))
            print('[核验] 批次 %s：factor_snapshot JSON 合法 %d/%d（非法 %d）'
                  % (batch, len(rows) - bad, len(rows), bad))
            assert bad == 0, '批次 %s 有 %d 行 JSON 非法 → 回放库口径读不出来' % (batch, bad)
            sec = con.execute(
                "select count(*), min(c), max(c) from (select trade_date, count(*) c from %s "
                "where replay_batch=? group by 1)" % TABLE, (batch,)).fetchone()
            print('[核验] 批次 %s：每截面行数 min=%d max=%d（共 %d 个截面）' % (batch, sec[1], sec[2], sec[0]))
        # R4（结构性核验）：实盘表行数/日期数须与**改动前快照**一致 → 一致即证明实盘未被触碰。
        # 基线不写死（它随每日进化增长：方案写的是 1,096 行/16 日期，2026-09-12 实测已是 1,184/17），
        # 改动前后各取一次对比即可。
        se = con.execute('select count(*), count(distinct trade_date) from strategy_evolution').fetchone()
        print('[核验] R4 实盘表 %d 行 / %d 个日期（须与改动前快照一致）' % (se[0], se[1]))
        return 0
    finally:
        con.close()


def _json_ok(s) -> bool:
    try:
        json.loads(s) if s else None
        return True
    except Exception:  # noqa: BLE001
        return False


def _assert_range(rows: list[tuple], date_from: str | None, date_to: str | None) -> None:
    """区间口径硬断言：载荷里不得出现区间外的 `trade_date`（防"写多了"这种不可逆外发）。"""
    if not (date_from or date_to):
        return
    dates = [r[0] for r in rows]
    lo, hi = min(dates), max(dates)
    if date_from and lo < date_from:
        raise SystemExit('[拒写] 载荷含区间下界之前的交易日：%s < %s' % (lo, date_from))
    if date_to and hi > date_to:
        raise SystemExit('[拒写] 载荷含区间上界之后的交易日：%s > %s' % (hi, date_to))
    print('[自校验] 区间断言通过：载荷 %s ~ %s 落在 [%s, %s] 内（%d 个截面）'
          % (lo, hi, date_from or '-inf', date_to or '+inf', len(set(dates))))


# ---------------- ④ 真写生产（受开关管制）----------------
def cmd_commit(args) -> int:
    """真写生产：默认拒跑，只有 REPLAY_SHADOW_WRITE=prod 才放行（= 独立批准的技术落点）。"""
    if os.environ.get(WRITE_SWITCH_ENV) != 'prod':
        raise SystemExit(
            '[拒写] 开关未打开。本单红线是"只实现不实写"，需 DSH 独立批准后设置环境变量\n'
            '        %s=prod 再执行本命令。当前值：%r' % (WRITE_SWITCH_ENV, os.environ.get(WRITE_SWITCH_ENV)))
    if not args.confirm:
        raise SystemExit('[拒写] 缺少 --confirm（写入生产库不可逆外发，需二次确认）')
    rows, batch = build_payload(date_from=args.date_from, date_to=args.date_to, batch=args.batch)
    _payload_self_check(rows, batch, expect_testdb=not (args.date_from or args.date_to))
    _assert_range(rows, args.date_from, args.date_to)
    target = os.path.abspath(args.db or PROD_DB)
    print('[写入] 目标 %s' % target)
    res = write_rows(target, rows, batch)
    print('[写入] 批次 %s：%d 行 → %d 行（本次新增 %d / 截面 %d）'
          % (batch, res['before'], res['after'], res['inserted'], res['sections']))
    return 0


# ---------------- ⑤ 回滚 ----------------
def cmd_rollback(args) -> int:
    """回滚：生成可执行 SQL；加 --execute（且开关=prod）才真删。"""
    db = args.db or PROD_DB
    batch = args.batch
    if not batch:
        con = _ro(db)
        row = con.execute(
            "select replay_batch from %s where strategy_type=? group by 1 "
            "order by max(trade_date) desc limit 1" % TABLE, (STRATEGY_TYPE,)).fetchone()
        con.close()
        if not row:
            raise SystemExit('[回滚] 目标库里没有 %s 批次可删' % STRATEGY_TYPE)
        batch = row[0]

    sql = (
        '-- 回滚：删除批次 %s（回放表专属；实盘表 strategy_evolution 不在删除范围）\n'
        'DELETE FROM %s WHERE replay_batch = \'%s\';\n'
        '\n'
        '-- 核验：应为 0\n'
        'SELECT COUNT(*) FROM %s WHERE replay_batch = \'%s\';\n'
        '\n'
        '-- 核验 R4：实盘表行数/日期数须与**改动前快照**一致（方案写的基线是 1096 行/16 日期，\n'
        '--          2026-09-12 实测已增至 1184 行/17 日期 → 用备份快照现场取基线，别照抄常数）\n'
        'SELECT COUNT(*), COUNT(DISTINCT trade_date) FROM strategy_evolution;\n'
        '\n'
        '-- 可选 R2（回收磁盘，DELETE 不归还空间，必须 VACUUM 才缩；'
        '只在 03:00 窗口、独占锁、分钟级）：\n'
        '-- VACUUM;\n' % (batch, TABLE, batch, TABLE, batch))

    os.makedirs(REPORTS_DIR, exist_ok=True)
    out = args.out or os.path.join(
        REPORTS_DIR, 'replay_shadow_rollback_%s.sql' % dt.datetime.now().strftime('%Y%m%d'))
    with open(out, 'w', encoding='utf-8') as f:
        f.write(sql)
    print('[回滚] SQL 已落 %s\n' % out)
    print(sql)

    if args.execute:
        # 开关只管**生产库**：对副本/测试库执行回滚无条件放行（否则无法预演回滚），
        # 对生产库则必须 REPLAY_SHADOW_WRITE=prod —— 这样"停写入开关"依然拦得住生产写入。
        if os.path.abspath(db) == os.path.abspath(PROD_DB) and os.environ.get(WRITE_SWITCH_ENV) != 'prod':
            raise SystemExit('[拒执行] 目标是生产库，开关未打开（%s=prod 才放行）' % WRITE_SWITCH_ENV)
        con = sqlite3.connect(db, timeout=10)
        try:
            _assert_unique(con)
            n0 = con.execute('select count(*) from %s where replay_batch=?' % TABLE, (batch,)).fetchone()[0]
            con.execute('DELETE FROM %s WHERE replay_batch=?' % TABLE, (batch,))
            con.commit()
            n1 = con.execute('select count(*) from %s where replay_batch=?' % TABLE, (batch,)).fetchone()[0]
            se = con.execute('select count(*), count(distinct trade_date) from strategy_evolution').fetchone()
            print('[回滚] 已执行：批次 %s %d → %d 行；实盘表 %d 行 / %d 日期' % (batch, n0, n1, se[0], se[1]))
        finally:
            con.close()
    return 0


# ---------------- CLI ----------------
def _add_range_args(p) -> None:
    """区间口径三参数（不传 = 原月末口径，行为逐字不变）。"""
    p.add_argument('--from', dest='date_from', metavar='YYYY-MM-DD', help='区间下界（含）；给了即走日频区间口径')
    p.add_argument('--to', dest='date_to', metavar='YYYY-MM-DD', help='区间上界（含）')
    p.add_argument('--batch', help='批次号（区间口径默认 <宇宙><起>-<止>；月末口径默认 <宇宙>_<最新截面日>；见 make_batch_name）')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='回放库影子写入（备份/干跑/核验/写入/回滚）')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('backup', help='SQLite .backup 改前备份 + 行数/完整性校验')
    p.add_argument('--out', help='备份输出路径（默认 data/backups/stock_tool_pre_replay_shadow_<时间戳>.db）')
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser('dry-run', help='在副本上跑真实写入代码路径（拒绝以生产库为目标）')
    p.add_argument('--db', required=True, help='目标库（副本 / 测试库）')
    _add_range_args(p)
    p.set_defaults(func=cmd_dry_run)

    p = sub.add_parser('verify', help='读回核验：行数/截面/JSON 合法率/实盘表未动')
    p.add_argument('--db', default=PROD_DB)
    p.add_argument('--batch', help='默认取表内最后一个批次')
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser('commit', help='真写生产（需 REPLAY_SHADOW_WRITE=prod + --confirm）')
    p.add_argument('--db', default=PROD_DB)
    p.add_argument('--confirm', action='store_true', help='二次确认')
    _add_range_args(p)
    p.set_defaults(func=cmd_commit)

    p = sub.add_parser('rollback', help='生成回滚 SQL；--execute 才真删')
    p.add_argument('--db', default=PROD_DB)
    p.add_argument('--batch', help='默认取表内最后一个 factor_panel 批次')
    p.add_argument('--out', help='SQL 输出路径')
    p.add_argument('--execute', action='store_true', help='真执行删除（需 REPLAY_SHADOW_WRITE=prod）')
    p.set_defaults(func=cmd_rollback)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
