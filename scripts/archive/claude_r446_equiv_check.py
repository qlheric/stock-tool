# -*- coding: utf-8 -*-
"""R446 关闭态等价实测（派单 §三.② 硬判据 · **可复算**）。

判据原文：「把开关**关着**跑一遍，产出与改动前逐字节比对（`strategy_parameter` 全表 dump
的 md5、或选股侧关键函数的返回）**必须一致**」。

做法：**新建一个一次性空库**（不与测试库/生产库共用），同一夹具同一天，跑两遍：
  A. 改动前的模块文件（`strategy_evolve_params.py.bak-claude-r446-20260926`，importlib 按路径加载）
  B. 现模块，且 `settings.phase4_board_params = False`
各跑 `evolve_parameters(days=6, min_samples=5)`，对 `strategy_parameter` 全表
（全字段 · 按 id 排序 · json 规范化）取 md5，**必须逐位一致**。

安全性：`DATABASE_URL` 在导入 app 之前被指向 `data/_r446_equiv_tmp.db`（脚本自建自删），
自带保险丝：库名不含 `r446_equiv` 立即中止。

用法：`backend/.venv/Scripts/python.exe scripts/claude_r446_equiv_check.py`
"""
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

# 中文 Windows 默认控制台是 GBK：本脚本末尾会打印 `⇒`，不重配 stdout 会
# UnicodeEncodeError 崩在**第 ④ 条「非空校验」**（唯一的假绿保险丝）⇒ 必须放在任何输出之前。
# 同族：AGENTS.md v1.8.76（`collision_lint.py` 同坑，本轮为第 2 次实测）。
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(r"G:\workagent1\stock-tool")
TMPDB = ROOT / "data" / "_r446_equiv_tmp.db"
LEGACY = ROOT / "backend" / "app" / "services" / "strategy_evolve_params.py.bak-claude-r446-20260926"

sys.path.insert(0, str(ROOT / "backend"))
if TMPDB.exists():
    TMPDB.unlink()  # 全新空库，确保两遍起点一致
os.environ["DATABASE_URL"] = "sqlite:///" + TMPDB.as_posix()

from app.core.config import settings  # noqa: E402

_db = str(settings.database_url)
assert "r446_equiv" in _db, "保险丝：库指向非一次性库，已中止 -> %s" % _db
print("一次性库:", _db)

from sqlalchemy import select  # noqa: E402

from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.models.board import StockBoard  # noqa: E402
from app.models.indicator import IndicatorDaily  # noqa: E402
from app.models.kline import KlineDaily  # noqa: E402
from app.models.strategy_parameter import StrategyParameter  # noqa: E402

DATES = ["2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04", "2026-09-05", "2026-09-08"]
DAYS, MIN_SAMPLES = len(DATES), 5


def seed() -> None:
    """造**必然落库**的回放场（否则「等价」是空表等价 = 假绿）：

    - `600001-600003`（金融行业）rsi=25 ⇒ 默认 threshold=30 命中、**亏**（日收益 -1%）；
    - `600004-600006`（金融行业）rsi=18 ⇒ 默认命中、**赚**（日收益 +1%），threshold=20 仍命中；
    - `300001-300003`（无 board 映射 ⇒ `_board_of` 返回 `未分类`）rsi=25、亏。

    ⇒ 默认 threshold=30：9 只命中、胜率 33.3%；threshold=20：3 只命中、胜率 100%
      ⇒ **默认参数不是最优**，`_save_param` 必被调用（关闭态也应落 `('全部','全部',stype)` 行）。
    """
    db = SessionLocal()
    try:
        board_map = {"600001": "金融行业", "600002": "金融行业", "600003": "金融行业",
                     "600004": "金融行业", "600005": "金融行业", "600006": "金融行业",
                     "300001": "", "300002": "", "300003": ""}
        for sym, board in board_map.items():
            if board:
                db.add(StockBoard(symbol=sym, name=sym, board=board))
            rsi, pct = (18.0, 1.0) if sym >= "600004" and sym <= "600006" else (25.0, -1.0)
            ts = f"{sym}.SH"
            pre = 8.0
            for d in DATES:
                db.add(IndicatorDaily(ts_code=ts, trade_date=d, ma5=10.0, ma10=9.0, ma20=8.0,
                                      ma60=7.0, rsi14=rsi, vol_ratio=1.0, kdj_k=30.0, kdj_d=20.0))
                db.add(KlineDaily(ts_code=ts, trade_date=d, open=pre, high=pre * 1.01,
                                  low=pre * 0.99, close=pre * (1 + pct / 100), pre_close=pre,
                                  pct_chg=pct, vol=1000.0, amount=1e6))
        db.commit()
    finally:
        db.close()


def clear_params() -> None:
    db = SessionLocal()
    try:
        db.query(StrategyParameter).delete()
        db.commit()
    finally:
        db.close()


def dump_md5() -> tuple:
    """`strategy_parameter` 全表 dump（业务字段，按 id 排序）→ (md5, 行数, 板块集合, 时间戳列)。

    **剔除 `last_updated`**：`_save_param` 给它写 `datetime.now()`（秒级）⇒ 混进 dump 后
    md5 就从「内容指纹」退化成「同一秒内的巧合」（同一确定性夹具三次运行三个 md5：
    `84470427…` / `0f37dcc6…` / `2c118026…`）。剔除字段**单列回传并由调用方打印**，不静默丢。

    另：`updated_round` = `max(updated_round)+1`，在 `clear_params()` 之后确定为常量
    （B 与 B′ 两跑实测逐位相同）⇒ 保留在指纹内；若夹具改动导致它抖动，按同法剔除。
    """
    cols = (StrategyParameter.environment, StrategyParameter.board,
            StrategyParameter.strategy_type, StrategyParameter.params,
            StrategyParameter.default_params, StrategyParameter.sample_count,
            StrategyParameter.win_rate_3d, StrategyParameter.hit_rate_3d,
            StrategyParameter.avg_3d, StrategyParameter.updated_round)
    db = SessionLocal()
    try:
        rows = db.execute(select(*cols).order_by(StrategyParameter.id)).fetchall()
        stamps = [r[0] for r in db.execute(
            select(StrategyParameter.last_updated).order_by(StrategyParameter.id)).fetchall()]
    finally:
        db.close()
    blob = json.dumps([list(r) for r in rows], ensure_ascii=False, sort_keys=True)
    return (hashlib.md5(blob.encode("utf-8")).hexdigest(), len(rows),
            {r[1] for r in rows}, stamps)


def load_legacy():
    """把「改动前」的模块文件按路径加载为独立模块（与现模块同进程、同 settings）。

    注：留底文件名不是 `.py` 后缀，`spec_from_file_location` 认不出 loader，
    须显式用 `SourceFileLoader`。
    """
    from importlib.machinery import SourceFileLoader

    loader = SourceFileLoader("r446_legacy_sep", str(LEGACY))
    spec = importlib.util.spec_from_loader("r446_legacy_sep", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def main() -> int:
    assert LEGACY.exists(), "找不到改动前留底: %s" % LEGACY
    Base.metadata.create_all(bind=engine)
    seed()

    # 关掉 Optuna（`create_study` 未固定种子 ⇒ TPE 采样有随机性），强制走**确定性**网格穷举回退。
    # 两臂走同一条搜索路径，"关/开闸门"才是唯一变量（`v1.8.63①`：会抖的读数不是读数）。
    sys.modules["optuna"] = None

    # --- A. 改动前 ---
    legacy = load_legacy()
    clear_params()
    res_a = legacy.evolve_parameters(days=DAYS, min_samples=MIN_SAMPLES)
    md5_a, n_a, boards_a, ts_a = dump_md5()
    print("A 改动前 : md5=%s 行数=%d 板块=%s" % (md5_a, n_a, sorted(boards_a)))
    print("  A 返回键: %s" % sorted(res_a))
    print("  A 剔除列 last_updated（不参与 md5）: %s" % (sorted(set(ts_a)) or "—"))

    # --- B. 现模块 · 开关关闭 ---
    settings.phase4_board_params = False
    from app.services import strategy_evolve_params as now

    assert now._board_dim_enabled() is False, "开关未处于关闭态，本验证无效"
    clear_params()
    res_b = now.evolve_parameters(days=DAYS, min_samples=MIN_SAMPLES)
    md5_b, n_b, boards_b, ts_b = dump_md5()
    print("B 改动后 : md5=%s 行数=%d 板块=%s" % (md5_b, n_b, sorted(boards_b)))
    print("  B 返回键: %s" % sorted(res_b))
    print("  B 剔除列 last_updated（不参与 md5）: %s" % (sorted(set(ts_b)) or "—"))

    # --- B′. 现模块 · 关闭态·二跑：证明本夹具下读数**可复现**（否则 md5 比较本身没意义） ---
    clear_params()
    now.evolve_parameters(days=DAYS, min_samples=MIN_SAMPLES)
    md5_b2, n_b2, _, ts_b2 = dump_md5()
    print("B′ 再跑  : md5=%s 行数=%d" % (md5_b2, n_b2))
    print("  B′ 剔除列 last_updated（不参与 md5）: %s" % (sorted(set(ts_b2)) or "—"))
    print("  B  vs B′ 剔除列是否同属一个秒: %s" % (sorted(set(ts_b)) == sorted(set(ts_b2))))

    same = md5_a == md5_b
    stable = md5_b == md5_b2
    nonvacuous = n_a > 0
    print("\n① 夹具可复现（B 二跑一致）: %s" % stable)
    print("② 关闭态逐字节等价（A ≡ B）: %s（%s）" % (same, "md5 逐位一致" if same else "md5 不一致 ✗"))
    print("③ 两遍均只出现 board='全部': %s" % (boards_a == boards_b == {"全部"}))
    print("④ 非空校验（防「空表等价」假绿）: 行数=%d ⇒ %s"
          % (n_a, "非空，等价有内容" if nonvacuous else "**空表，判据无效 ✗**"))

    engine.dispose()  # 先释放 sqlite 文件句柄，否则 Windows 删不掉
    TMPDB.unlink(missing_ok=True)  # 收尾自删，不留垃圾
    return 0 if (same and stable and nonvacuous) else 1


if __name__ == "__main__":
    sys.exit(main())
