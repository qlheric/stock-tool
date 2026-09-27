# -*- coding: utf-8 -*-
"""口径对照：**回放库口径** vs **kline_daily 口径**，同指标差异表（每日可跑）。

派单：`20260912-0845-claude-replay-shadow-write` §二.2
方案：`Drafts/2026-09-13-replay-to-prod-plan-claude.md` §2.4（对照跑法）

== 两侧口径定义 ==
- **kline_daily 口径（基准）**：面板脚本读生产库 `kline_daily` 直算的面板 pkl。
  **2026-09-20 起默认 = 时点 PIT**（`PANEL_PKL_WRITE`，与写入器同源）；旧批次 a1–a5 的对照件
  是用**现行**面板跑的，属另一套宇宙，**不可与新批次读数混着看**（见 §宇宙闸门）。
- **回放库口径（影子，待批切换）**：从 `strategy_evolution_replay` 的 `factor_snapshot` JSON 读回。
- 两侧按 `(trade_date, ts_code)` 对齐；前向收益 `fwd5` **一律取基准侧**，这样差异只可能来自
  「因子值的搬运」而不是「前向收益变了」—— 这正是影子写入要验证的那一段。

== 同指标 ==
下游因子工厂（`scripts/claude_factor_backtest_v1.py`）报的就是**月末横截面 Spearman rank IC**，
故本文以它为「同指标」：逐因子给 `IC(基准) / IC(回放) / ΔIC`，外加值级 `逐位相等率 / max|Δ|`。
IC 汇总复用现成件 `financial_factor_service.ic_summary`（同一口径函数，不重写）。

== 用法 ==
    backend/.venv/Scripts/python.exe scripts/replay_caliber_compare.py
    # 指定库/批次（例如在副本上验证）：
    backend/.venv/Scripts/python.exe scripts/replay_caliber_compare.py --db data/backups/xxx.db --batch pit_20260930

产物（落 data/reports/，可被后续 ≥5 交易日逐日追加）：
    replay_caliber_compare_<batch>_<日期>.md / .csv   逐次快照
    replay_caliber_daily_log.csv                       逐日一行的累计日志
"""
import argparse
import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd

sys.stdout.reconfigure(encoding='utf-8')
# stderr 同口径：SystemExit(字符串) 的拒绝消息走 stderr，裸调下会按 CP936 写出（派单 20260920-1950 §四）
sys.stderr.reconfigure(encoding='utf-8', errors='replace')

BACKEND = r'G:\workagent1\stock-tool\backend'
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
from app.services.financial_factor_service import ic_summary  # noqa: E402

# 因子列定义只允许有一处 —— 从写入脚本 import，避免「对照时两边列不一样」这种假对照
# ⚠ 基准面板必须 = **写入器的源**（`PANEL_PKL_WRITE`，2026-09-20 起 = PIT）：
#   两侧一个现行一个时点 ⇒ 对照必定全线 FAIL（假对照，消费方清单 §二.1）。
from replay_shadow_write import (FACTOR_COLS, FACTOR_ONLY_COLS,  # noqa: E402
                                 PANEL_PKL_WRITE, PROD_DB, REPORTS_DIR, TABLE,
                                 UNIVERSE_LABEL, batch_universe, panel_universe)

# 防泄漏断言（派单 20260926-2220 §一.B）：取数入口必须保证特征面 ∩ fwd* == ∅
# 口径来源 = 上面那个 FACTOR_ONLY_COLS（本模块不另造白名单）
from pit_leakage_guard import guard_frame  # noqa: E402

REQUIRED_DOWNSTREAM = ['ts_code', 'trade_date', 'fwd1', 'fwd3', 'fwd5', 'fwd20',
                       'amount_20', 'amp20', 'beta']   # 下游 claude_factor_backtest_v1.py 必需列
MIN_N = 100   # 单截面最少股票数（与下游一致）


def _load_replay(db: str, batch: str | None) -> tuple[pd.DataFrame, str]:
    """读回放库 → 展开 factor_snapshot JSON 为同名列。JSON 非法行直接拒读（不静默跳过）。"""
    import sqlite3
    con = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
    try:
        if not batch:
            row = con.execute(
                "select replay_batch from %s where strategy_type='factor_panel' "
                "group by 1 order by max(trade_date) desc limit 1" % TABLE).fetchone()
            if not row:
                raise SystemExit('[对照] 库 %s 里没有 factor_panel 批次 —— 影子写入尚未执行，无法对照' % db)
            batch = row[0]
        rows = con.execute(
            "select trade_date, ts_code, factor_snapshot from %s where replay_batch=?" % TABLE,
            (batch,)).fetchall()
    finally:
        con.close()
    if not rows:
        raise SystemExit('[对照] 批次 %s 行数为 0' % batch)

    recs, bad = [], 0
    for d, ts, s in rows:
        try:
            obj = json.loads(s)
        except Exception:  # noqa: BLE001
            bad += 1
            continue
        obj.update({'trade_date': d, 'ts_code': ts})
        recs.append(obj)
    if bad:
        raise SystemExit('[对照] 批次 %s 有 %d/%d 行 factor_snapshot JSON 非法 → 回放库口径不可读，先修数据'
                         % (batch, bad, len(rows)))
    rep = pd.DataFrame(recs)
    # 防泄漏断言（派单 20260926-2220 §一.B）：`factor_snapshot` 的键集含 fwd1/3/5/20，
    # 本帧是**取数入口** ⇒ 在此把特征面钉死（剥标识列与标签列后必须 ⊆ FACTOR_ONLY_COLS）。
    # 新列悄悄混进快照 ⇒ 此处即红，不靠下游自觉。
    _feats = guard_frame(rep.columns, where='replay_caliber_compare._load_replay(batch=%s)' % batch)
    print('[防泄漏] 特征面 %d 列 ∩ fwd* = ∅ · 全部落在 FACTOR_ONLY_COLS 内 ✅' % len(_feats))
    print('[对照] 回放库口径：批次 %s，%d 行 / %d 个截面' % (batch, len(rep), rep['trade_date'].nunique()))
    return rep, batch


def _rank_ic(df: pd.DataFrame, col: str, tgt: str = 'fwd5_k') -> float | None:
    """单截面 Spearman rank IC（与下游 claude_factor_backtest_v1.py 的 _one 同实现）。

    ⚠ `tgt` 默认 `'fwd5_k'` 而非裸 `'fwd5'`（2026-09-17 改）：键集补进 `fwd*` 后，
    下面的 `merge(suffixes=('_k','_r'))` 会让**两侧都有** `fwd5` 列 ⇒ 被改名成
    `fwd5_k` / `fwd5_r`，裸名 `fwd5` 不再存在（原默认值直接 KeyError）。
    取 `_k` 侧 = 基准（kline_daily）侧的前向收益，正是本脚本既定口径
    「前向收益一律取基准侧，差异只可能来自因子值的搬运」。
    """
    s = df[[col, tgt]].dropna()
    if len(s) < MIN_N:
        return None
    v = s[col].rank().corr(s[tgt].rank())
    return None if pd.isna(v) else float(v)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='回放库口径 vs kline_daily 口径 同指标差异表')
    ap.add_argument('--db', default=PROD_DB, help='回放库（默认生产库，只读）')
    ap.add_argument('--batch', help='回放批次（默认取表内最新 factor_panel 批次）')
    ap.add_argument('--panel', default=PANEL_PKL_WRITE,
                    help='kline_daily 口径的面板 pkl（默认 = 写入器同源 = PIT）')
    ap.add_argument('--out-dir', default=REPORTS_DIR)
    ap.add_argument('--label', default='D1', help='本次对照的标签（D1/D2/...）')
    args = ap.parse_args(argv)

    rep, batch = _load_replay(args.db, args.batch)
    # 批次-宇宙一致性闸门（派单 20260920-1209 §二.3）：批次选择逻辑保持「取最新」不变，
    # 但**必须报出该批次的宇宙** —— 否则会拿新批次的产物去比旧口径的基准而毫无察觉。
    uni_b, uni_p = batch_universe(batch), panel_universe(args.panel)
    same_src = (uni_b == uni_p)
    print('[宇宙] 回放批次 %s = %s；基准面板 = %s ⇒ %s'
          % (batch, UNIVERSE_LABEL[uni_b], UNIVERSE_LABEL[uni_p],
             '同源（对照有效）' if same_src else '⚠ 不同源 ⇒ 本对照是假对照，先换 --batch 或 --panel'))
    panel = pd.read_pickle(args.panel)
    ok = panel['hist_days'] >= 60
    base = panel[ok & panel['fwd5'].notna()].copy()
    print('[对照] kline_daily 口径：面板 %d 行，其中可对照（hist_days>=60 且 fwd5 非空）%d 行' % (len(panel), len(base)))

    # ---------------- ① 键集对照（谁多谁少，先于数值对照）----------------
    secs = sorted(rep['trade_date'].unique())
    base_j = base[base['trade_date'].isin(secs)]
    key_rep = set(zip(rep['trade_date'], rep['ts_code']))
    key_base = set(zip(base_j['trade_date'], base_j['ts_code']))
    only_base, only_rep = key_base - key_rep, key_rep - key_base
    print('[键集] 交集 %d；仅基准有 %d；仅回放有 %d' % (len(key_rep & key_base), len(only_base), len(only_rep)))

    # 逐截面行数对照
    cnt_rep = rep.groupby('trade_date').size().rename('回放库行数')
    cnt_base = base_j.groupby('trade_date').size().rename('kline_daily 行数')
    cnt = pd.concat([cnt_base, cnt_rep], axis=1).fillna(0).astype(int)
    cnt['差'] = cnt['回放库行数'] - cnt['kline_daily 行数']
    n_sec_diff = int((cnt['差'] != 0).sum())
    print('[键集] 逐截面行数不一致的截面数：%d / %d' % (n_sec_diff, len(cnt)))

    # ---------------- ② 值级对照 + 同指标 IC 对照 ----------------
    j = base_j.merge(rep, on=['trade_date', 'ts_code'], suffixes=('_k', '_r'), how='inner')
    print('[对照] 交集样本 %d 行，进入 IC 计算' % len(j))
    _FACTOR_ONLY = set(FACTOR_ONLY_COLS)   # IC 只对纯因子算；标签列只做值级搬运比对
    print('[对照] 值级对照 %d 列（含标签）；IC 对照 %d 列（纯因子，已排除 fwd*）'
          % (len(FACTOR_COLS), len(FACTOR_ONLY_COLS)))
    rows = []
    for c in FACTOR_COLS:
        a, b = j['%s_k' % c], j['%s_r' % c]
        # ⚠ NaN==NaN 在 pandas 里是 False：直接 (a==b).mean() 会把"两侧都空"错记成"不相等"
        #   （实测 turn20/turn60 全 NaN → 相等率 0.0；relturn60 缺 15% → 0.912，全是这个假差异）。
        #   故只在**两侧都非空**的对上比数值，空值一致性单独统计。
        valid = a.notna() & b.notna()
        n_valid = int(valid.sum())
        one_side_null = int((a.isna() ^ b.isna()).sum())   # 仅一侧为空 = 真差异
        av, bv = a[valid], b[valid]
        d = (bv - av).abs()
        eq = float((av == bv).mean()) if n_valid else float('nan')
        # merge 的 suffixes=('_k','_r') 已把两侧列改名：基准侧 = <col>_k，回放侧 = <col>_r
        if c in _FACTOR_ONLY:
            ic_k = ic_summary([_rank_ic(g, '%s_k' % c) for _, g in j.groupby('trade_date')])
            # 回放侧 IC：因子列换成回放值、前向收益仍取基准侧（差异只可能来自"因子值搬运"这一段）
            jj = j.copy()
            jj['__f'] = b
            ic_r = ic_summary([_rank_ic(g, '__f') for _, g in jj.groupby('trade_date')])
        else:
            # 前向收益标签列 **不算 IC**：fwd5 对自己算恒 1.0（纯未来函数），fwd20 在本区间
            # 结构性全空 ⇒ 只会给 max|ΔIC| 汇总掺噪声。标签列仍留在值级对照里
            # —— 要验的正是"标签搬运是否逐位一致"。
            ic_k = ic_r = {'mean': None, 'n': 0}
        rows.append({
            '因子': c,
            '样本数': n_valid,
            '两侧皆空': int((a.isna() & b.isna()).sum()),
            '仅一侧为空': one_side_null,
            '逐位相等率': eq,
            'max|Δ|': float(d.max()) if n_valid else np.nan,
            '平均|Δ|': float(d.mean()) if n_valid else np.nan,
            '基准均值': float(av.mean()) if n_valid else np.nan,
            '回放均值': float(bv.mean()) if n_valid else np.nan,
            'IC_基准': ic_k['mean'], 'IC_回放': ic_r['mean'],
            'ΔIC': (ic_r['mean'] - ic_k['mean']) if (ic_k['mean'] is not None and ic_r['mean'] is not None) else None,
            'IC截面数': ic_k['n'],
        })
    df = pd.DataFrame(rows)
    # 逐因子「一致」判据：无单侧空值 且（无非空对 或 全部逐位相等）
    df['一致'] = (df['仅一侧为空'] == 0) & (df['逐位相等率'].isna() | (df['逐位相等率'] == 1.0))
    n_ident = int(df['一致'].sum())
    max_abs = float(df['max|Δ|'].max())
    max_dic = max((abs(r['ΔIC']) for r in rows if r['ΔIC'] is not None), default=0.0)
    print('[对照] 逐位完全相等的因子 %d/%d；全因子 max|Δ| = %.3g；max|ΔIC| = %.3g'
          % (n_ident, len(FACTOR_COLS), max_abs, max_dic))

    # ---------------- ③ 切换就绪度：回放库能不能供出下游全部列 ----------------
    supplied = set(FACTOR_COLS) | {'trade_date', 'ts_code'}
    missing = [c for c in REQUIRED_DOWNSTREAM if c not in supplied]
    extra_missing = [c for c in panel.columns if c not in supplied and c not in missing]
    print('[就绪度] 下游必需但回放库**供不出**的列：%s' % (missing or '（无）'))

    # ---------------- ④ 落盘 ----------------
    os.makedirs(args.out_dir, exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d')
    tag = '%s_%s' % (batch, stamp)
    csv_path = os.path.join(args.out_dir, 'replay_caliber_compare_%s.csv' % tag)
    md_path = os.path.join(args.out_dir, 'replay_caliber_compare_%s.md' % tag)
    log_path = os.path.join(args.out_dir, 'replay_caliber_daily_log.csv')

    out = df.copy()
    out.insert(0, '对照标签', args.label)
    out.insert(1, '回放批次', batch)
    out.to_csv(csv_path, index=False, encoding='utf-8-sig')

    verdict = ('两侧逐位一致（影子写入未失真）' if n_ident == len(FACTOR_COLS) and not only_base and not only_rep
               else '存在差异 → 先归因，勿切换')
    if not same_src:
        # 不同源时上面那条结论没有意义（比的是两套宇宙）⇒ 覆盖为无效；无逗号，保持 CSV 可解析
        verdict = '定宇宙校验失败：批次宇宙 %s ≠ 基准面板宇宙 %s ⇒ 假对照，结论无效' % (uni_b, uni_p)
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write('# 回放库口径 vs kline_daily 口径 · 同指标差异表（%s）\n\n' % args.label)
        f.write('- 生成时间：%s\n' % dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        f.write('- 回放库：`%s` 批次 `%s`（只读）\n' % (args.db, batch))
        f.write('- **批次宇宙：`%s` = %s**\n' % (uni_b, UNIVERSE_LABEL[uni_b]))
        f.write('- 基准（kline_daily 口径）：`%s` —— 宇宙 `%s` = %s；与批次%s\n'
                % (args.panel, uni_p, UNIVERSE_LABEL[uni_p],
                   '**同源（对照有效）**' if same_src else '**不同源 ⇒ 假对照**'))
        f.write('- 键集：交集 %d / 仅基准 %d / 仅回放 %d；逐截面行数不一致的截面 %d 个\n'
                % (len(key_rep & key_base), len(only_base), len(only_rep), n_sec_diff))
        f.write('- **结论：%s**\n\n' % verdict)
        f.write('## ① 逐因子值级 + IC 对照\n\n')
        f.write(df.to_markdown(index=False, floatfmt='.6g'))
        f.write('\n\n## ② 逐截面行数对照\n\n')
        f.write(cnt.to_markdown())
        f.write('\n\n## ③ 切换就绪度\n\n')
        f.write('下游 `claude_factor_backtest_v1.py` 必需而回放库 `factor_snapshot` **未存**的列：\n\n')
        f.write('`%s`\n\n' % '`, `'.join(missing or ['（无）']))
        if extra_missing:
            f.write('面板另有未进快照的列（下游暂未用）：`%s`\n\n' % '`, `'.join(extra_missing))
        f.write('> 快照键集自 2026-09-17 起为 **19**（15 因子 + 4 前向收益标签 `fwd1/fwd3/fwd5/fwd20`），'
                '故"丢前向收益"这一未就绪原因已消除。\n'
                '> ⚠ 但 `fwd*` 是**标签不是因子**：本表的 IC 列只对 15 个纯因子计算，'
                '标签列仅做值级搬运比对（见 `FACTOR_ONLY_COLS`）。\n')
    print('[落盘] %s\n[落盘] %s' % (md_path, csv_path))

    with open(log_path, 'a', encoding='utf-8-sig') as f:
        if os.path.getsize(log_path) == 0:
            f.write('日期,标签,回放批次,回放行数,截面数,交集,仅基准,仅回放,逐位相等因子数,因子数,max|Δ|,max|ΔIC|,结论\n')
        f.write('%s,%s,%s,%d,%d,%d,%d,%d,%d,%d,%.3g,%.3g,%s\n'
                % (stamp, args.label, batch, len(rep), len(secs), len(key_rep & key_base), len(only_base),
                   len(only_rep), n_ident, len(FACTOR_COLS), max_abs, max_dic, verdict))
    print('[落盘] %s（逐日追加）' % log_path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
