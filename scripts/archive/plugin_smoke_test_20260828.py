# -*- coding: utf-8 -*-
"""4个新装插件冒烟验证: rich / pandas_ta(ta-classic) / empyrical / optuna
用法: .venv\\Scripts\\python.exe scripts\\plugin_smoke_test_20260828.py
"""
import sys

ok = True

def check(name, fn):
    global ok
    try:
        fn()
        print(f"[OK] {name}")
    except Exception as e:
        ok = False
        print(f"[FAIL] {name}: {type(e).__name__}: {e}")

# ---- rich ----
def t_rich():
    from rich.console import Console
    from rich.progress import Progress
    c = Console()
    c.print("[green]rich console OK[/green]")
    with Progress() as p:
        task = p.add_task("smoke", total=3)
        for i in range(3):
            p.update(task, advance=1)
    print("rich version:", end=" ")
    import rich
    print(getattr(rich, "__version__", "n/a"))

# ---- pandas_ta (pandas-ta-classic, 导入名为 pandas_ta_classic) ----
def t_pandas_ta():
    import numpy as np
    import pandas as pd
    import pandas_ta_classic as ta
    print("pandas_ta version:", getattr(ta, "version", "n/a"))
    rng = np.random.default_rng(7)
    close = pd.Series(10 + np.cumsum(rng.normal(0.1, 0.5, 80)))
    sma = ta.sma(close, length=5)
    rsi = ta.rsi(close, length=14)
    macd = ta.macd(close)
    bbands = ta.bbands(close, length=20, std=2)
    assert sma is not None and rsi is not None
    assert macd is not None and bbands is not None
    print("sma tail:", sma.tail(2).tolist())

# ---- empyrical (empyrical-reloaded) ----
def t_empyrical():
    import empyrical as ep
    import numpy as np
    print("empyrical version:", getattr(ep, "__version__", "n/a"))
    rng = np.random.default_rng(42)
    rets = rng.normal(0.001, 0.02, 120)  # 120 daily returns
    sharpe = ep.sharpe_ratio(rets)
    sortino = ep.sortino_ratio(rets)
    mdd = ep.max_drawdown(rets)
    calmar = ep.calmar_ratio(rets)
    ann = ep.annual_return(rets)
    print(f"sharpe={sharpe:.3f} sortino={sortino:.3f} mdd={mdd:.3f} calmar={calmar:.3f} ann={ann:.3f}")

# ---- optuna ----
def t_optuna():
    import optuna
    print("optuna version:", optuna.__version__)

    def objective(trial):
        x = trial.suggest_float("x", -10, 10)
        y = trial.suggest_float("y", -10, 10)
        return (x - 1) ** 2 + (y + 2) ** 2

    study = optuna.create_study(direction="minimize")
    study.optimize(objective, n_trials=12, show_progress_bar=False)
    print("best:", study.best_params, "value:", round(study.best_value, 4))

check("rich", t_rich)
check("pandas_ta", t_pandas_ta)
check("empyrical", t_empyrical)
check("optuna", t_optuna)

print("ALL OK" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
