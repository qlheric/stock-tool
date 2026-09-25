# -*- coding: utf-8 -*-
# author: DSH   (2026-09-20 · 本会话创建 · 供空闲审计识别)
"""口径守卫（PIT / 标签列）—— 把"两条口径"写成**跑得起来、而且能红**的检查。

出处（`AGENTS.md v1.8.42`：口径必须落成"能红"的代码/测试；只有文档承诺 = 尚未生效）：
  · 今日五库审计中 4 个库各自独立收敛到同一件事 —— 把纪律写成可失败的检查：
    `ai-hedge-fund/hedge_fund/data/test_client_contract.py:109-118`（断言泄漏参数**不存在**）、
    `Vibe-Trading/agent/src/factors/bench_runner_strict.py:369-378`（随机对照**无默认值**，漏传即 TypeError）、
    `Vibe-Trading/agent/tests/factors/test_lookahead.py:174-195`、
    `daily_stock_analysis/apps/dsa-web/tests/ui_governance.test.ts:32-41`（源码扫描式治理）。

本文件守两条**今天真实踩过的**口径：
  A. **标签列不得当因子用**：`FACTOR_COLS` 含 4 个前向收益标签（fwd1/3/5/20），
     消费方必须用 `FACTOR_ONLY_COLS`（`replay_shadow_write.py:90-99`）。
  B. **研究脚本必须读时点 PIT 面板**：`20260920-1223` 那次"切换在结构上失效"，
     正是因为没有任何检查锁住"哪个脚本该读哪个面板"。

设计要点：**检查逻辑是纯函数**，测试既跑**真实文件**，也跑**合成坏样本**（阳性对照，`v1.8.19③`）——
后者证明"这道闸门真的会红"，而不是一道永远为真的断言。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

# ---------------------------------------------------------------- 路径
REPO = Path(__file__).resolve().parents[2]          # ...\stock-tool
SCRIPTS = REPO / 'scripts'
WRITER = SCRIPTS / 'replay_shadow_write.py'


# ---------------------------------------------------------------- 纯函数：检查逻辑（可被合成输入喂红）
def check_factor_only_cols(all_cols: list[str], only_cols: list[str]) -> list[str]:
    """返回违规说明列表（空 = 通过）。规则：

    ① `FACTOR_ONLY_COLS` 里**不得**出现任何 `fwd*`（它正是"标签不许当因子"的唯一保证）；
    ② 它必须是 `FACTOR_COLS` 的子集（不许手抄出额外的列）；
    ③ `FACTOR_COLS` 必须**确实含**前向标签，否则说明标签列被悄悄挪走、本守卫失去意义（fail-closed）。
    """
    bad: list[str] = []
    leaked = [c for c in only_cols if c.startswith('fwd')]
    if leaked:
        bad.append('FACTOR_ONLY_COLS 混入标签列：%s' % leaked)
    extra = [c for c in only_cols if c not in all_cols]
    if extra:
        bad.append('FACTOR_ONLY_COLS 含 FACTOR_COLS 之外的列（疑似手抄）：%s' % extra)
    if not [c for c in all_cols if c.startswith('fwd')]:
        bad.append('FACTOR_COLS 里一个 fwd* 标签都没有 —— 守卫失去观测面（本检查会永远为真）')
    return bad


PANEL_RE = re.compile(r'^\s*PANEL\s*=\s*r?[\'"](?P<path>[^\'"]+)[\'"]', re.M)


def check_panel_contract(source: str, expected_file: str) -> list[str]:
    """源码文本 → 违规列表（空 = 通过）。断言 `PANEL = r'...'` 的**文件名**与契约一致。"""
    m = PANEL_RE.search(source)
    if not m:
        return ['源码里找不到 `PANEL = ...` 常量（契约无法核对 ⇒ fail-closed）']
    got = Path(m.group('path')).name
    if got != expected_file:
        return ['PANEL 指向 %s，契约要求 %s' % (got, expected_file)]
    return []


def check_timer_free_first_paint(source: str) -> list[str]:
    """首屏不得依赖 JS 定时器（`AGENTS.md v1.8.40`：豆包方向 B 的截图整段零墨即此因）。

    判据：源码里出现 `opacity = 0` / `opacity:0` 时，必须**同时**存在显式的无动效通道标记
    （`?static` / `prefers-reduced-motion`），否则视为"首屏可能不可见"。
    """
    bad: list[str] = []
    transparent = re.search(r'opacity\s*[:=]\s*0\b', source)
    if transparent:
        has_escape = ('static' in source) or ('prefers-reduced-motion' in source)
        if not has_escape:
            bad.append('存在 `opacity=0` 但没有无动效通道（?static / prefers-reduced-motion）'
                       ' ⇒ 首屏可能整段不可见（v1.8.40）')
    return bad


# ---------------------------------------------------------------- A. 标签列守卫（读真实常量）
def _writer_constants() -> tuple[list[str], list[str]]:
    """用 **AST 读**两个常量（**不执行**该脚本：它模块级 `sys.stdout.reconfigure` 会干扰 pytest 捕获）。

    `FACTOR_COLS` 必须是字面量列表；
    `FACTOR_ONLY_COLS` 允许两形态：① 字面量列表 ② 由 `FACTOR_COLS` 过滤 `fwd*` 的推导式。
    形态②时按**同一规则**复算期望值；并**单独断言它确实是按 fwd 过滤推导的** ——
    否则有人手抄一份"看起来对"的列表，本守卫就白立了（写入器 `:98` 的注释明文禁止手抄）。
    """
    src = WRITER.read_text(encoding='utf-8')
    tree = ast.parse(src)
    found: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    found[t.id] = node.value

    all_node = found.get('FACTOR_COLS')
    assert isinstance(all_node, ast.List), 'FACTOR_COLS 不是字面量列表'
    all_cols = [e.value for e in all_node.elts if isinstance(e, ast.Constant)]

    only_node = found.get('FACTOR_ONLY_COLS')
    if isinstance(only_node, ast.List):
        only = [e.value for e in only_node.elts if isinstance(e, ast.Constant)]
        derived_by_fwd = False
    elif isinstance(only_node, ast.ListComp):
        txt = ast.unparse(only_node).replace('"', "'")
        derived_by_fwd = "startswith('fwd')" in txt
        only = [c for c in all_cols if not c.startswith('fwd')]
    else:
        raise AssertionError('FACTOR_ONLY_COLS 形态无法识别：%r' % type(only_node).__name__)

    assert derived_by_fwd, ('FACTOR_ONLY_COLS 不是按 fwd* 过滤推导出来的 —— '
                            '禁手抄（写入器 :98 明文），否则标签泄漏可能悄悄发生')
    return all_cols, only


def test_factor_only_cols_excludes_labels():
    """真实常量：纯因子集不含 fwd*、是全集子集、且全集确实含标签。"""
    all_cols, only = _writer_constants()
    assert check_factor_only_cols(all_cols, only) == []
    assert len(all_cols) == 19, 'FACTOR_COLS 应为 19 列（15 因子 + 4 标签），实际 %d' % len(all_cols)
    assert len(only) == 15, 'FACTOR_ONLY_COLS 应为 15 列，实际 %d' % len(only)


# ---------------------------------------------------------------- B. 面板契约（哪个脚本读哪个宇宙）
# 契约表本身就是**口径文书**：每一行都要写清"为什么它该读这个面板"。
PANEL_CONTRACT = {
    'claude_factor_backtest_v1.py': (
        'claude_factor_panel_pit_v1.pkl', '研究 / IC 口径 ⇒ 必须时点宇宙（PIT）'),
    'claude_quality_long_v1.py': (
        'claude_factor_panel_pit_v1.pkl', '研究 / IC 口径 ⇒ 必须时点宇宙（PIT）'),
    'claude_lowdecile_grayscale.py': (
        'claude_factor_panel_v1.pkl', '实盘日清单口径 ⇒ 恒为现行面板（**有意**，见 20260920-1142）'),
}


@pytest.mark.parametrize('fname,expected', [(k, v[0]) for k, v in PANEL_CONTRACT.items()])
def test_research_panel_contract(fname, expected):
    p = SCRIPTS / fname
    assert p.exists(), '契约表里的脚本不存在：%s' % p
    assert check_panel_contract(p.read_text(encoding='utf-8'), expected) == []


# ---------------------------------------------------------------- 阳性对照：证明上面每一道闸门**真的会红**
def test_guard_A_can_go_red():
    """把 fwd5 塞进"纯因子"集 ⇒ 必须被判违规（否则 A 闸门是假的）。"""
    bad = check_factor_only_cols(['turn20', 'fwd5'], ['turn20', 'fwd5'])
    assert bad and any('混入标签列' in b for b in bad), '阳性对照失败：标签泄漏未被拦住'


def test_guard_A_fails_closed_when_no_labels():
    """全集里没有标签 ⇒ 说明观测面没了，必须**报错**而不是静默通过。"""
    bad = check_factor_only_cols(['turn20', 'beta'], ['turn20', 'beta'])
    assert bad and any('观测面' in b for b in bad), 'fail-closed 失效：无标签时竟然通过'


def test_guard_B_can_go_red():
    """合成一段"读错面板"的源码 ⇒ 必须被判违规。"""
    synth = "PANEL = r'G:\\x\\data\\cache\\claude_factor_panel_v1.pkl'\n"
    bad = check_panel_contract(synth, 'claude_factor_panel_pit_v1.pkl')
    assert bad, '阳性对照失败：读错面板未被拦住'
    ok = check_panel_contract("PANEL = r'G:\\x\\claude_factor_panel_pit_v1.pkl'\n",
                              'claude_factor_panel_pit_v1.pkl')
    assert ok == [], '正确面板被误判为违规（假阳性）'


def test_guard_B_fails_closed_when_constant_missing():
    """源码里没有 PANEL 常量 ⇒ 契约无法核对，必须报错而非通过。"""
    bad = check_panel_contract('# 这文件没有 PANEL 常量\n', 'whatever.pkl')
    assert bad, 'fail-closed 失效：找不到常量竟然通过'


def test_guard_C_first_paint_timer():
    """`v1.8.40` 守卫：opacity=0 且无无动效通道 ⇒ 红；有通道或本就没有 ⇒ 绿。"""
    bad_src = "<script>row.style.opacity=0; setTimeout(()=>{row.style.opacity=1}, i*55)</script>"
    assert check_timer_free_first_paint(bad_src), '阳性对照失败：首屏定时器未被拦住'
    assert check_timer_free_first_paint(bad_src + "/* ?static=1 */") == [], '有无动效通道却被误判'
    assert check_timer_free_first_paint("<div>纯静态，无动画</div>") == [], '无动画却被误判'


# ---------------------------------------------------------------- 独立运行入口（给定时任务用）
if __name__ == '__main__':
    # 为什么要有这个块（`AGENTS.md v1.8.42` 的落地要求）：
    #   本仓**没有任何 pytest 执行入口**（全量 `pytest -q` 是文档里的手工步骤，341+ 例、5–25 分钟），
    #   所以只写测试文件 = 检查没人跑 = 仍然等于文档。
    #   此块让同一套检查函数**可被定时任务以 kind=command 直接跑**：不起 pytest、不拉 conftest、
    #   零 API 成本，且**违规即 exit 1**（定时任务台账会打红）。
    import sys

    failures: list[str] = []

    all_cols, only = _writer_constants()
    failures += check_factor_only_cols(all_cols, only)

    for _fname, (_expected, _why) in PANEL_CONTRACT.items():
        _p = SCRIPTS / _fname
        if not _p.exists():
            failures.append('%s 不存在（契约表要求它读 %s：%s）' % (_fname, _expected, _why))
            continue
        failures += ['%s: %s' % (_fname, msg)
                     for msg in check_panel_contract(_p.read_text(encoding='utf-8'), _expected)]

    if failures:
        print('[口径守卫] ❌ 未通过 %d 项：' % len(failures))
        for f in failures:
            print('   -', f)
        sys.exit(1)
    print('[口径守卫] ✅ 全过：纯因子 %d 列无标签泄漏 · %d 个脚本的面板契约吻合'
          % (len(only), len(PANEL_CONTRACT)))
    sys.exit(0)
