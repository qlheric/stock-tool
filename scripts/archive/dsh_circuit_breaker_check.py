# -*- coding: utf-8 -*-
"""熔断器行为回归（2026-09-11 事故后加）：**格式错误不得计入熔断**。

事故回顾：`akshare_adapter.get_kline_minute` 因新浪返回体变更抛裸 `IndexError`；
它带 `@retry(max_tries=3)` → 每只股票记 3 次失败 → 两只股票即达阈值 5 → 打开**全局熔断**
（熔断器跨数据源共享）→ 连正常的腾讯快照源也被挡 → 首页「数据源失败 / 数据源熔断中」。

本脚本锁死修好后的语义：
  1) `SourceFormatError` → 不重试、不计数、**不打开熔断**（其它数据源不受影响）；
  2) 普通网络异常 → 照旧重试并按阈值熔断（保护机制不能被削弱）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app.collectors import base  # noqa: E402
from app.collectors.base import CircuitOpenError, SourceFormatError, retry  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  {'✅' if cond else '❌'} {name}{(' — ' + detail) if detail else ''}")
    if not cond:
        FAILS.append(name)


def reset() -> None:
    with base._circuit_lock:
        base._circuit["failures"] = 0
        base._circuit["open_until"] = 0.0


def state() -> tuple[int, float]:
    with base._circuit_lock:
        return base._circuit["failures"], base._circuit["open_until"]


def main() -> int:
    calls = {"n": 0}

    @retry(max_tries=3, base_delay=0.01)
    def fmt_fail(sym: str):
        calls["n"] += 1
        raise SourceFormatError(f"返回体异常 {sym}")

    @retry(max_tries=3, base_delay=0.01)
    def net_fail(sym: str):
        calls["n"] += 1
        raise ConnectionError("connection reset")

    print("[1] 格式错误：不重试、不计数、不熔断")
    reset()
    calls["n"] = 0
    try:
        fmt_fail("600519")
        check("抛出异常（不静默吞掉）", False, "没有抛异常")
    except SourceFormatError:
        check("抛出 SourceFormatError", True)
    except CircuitOpenError:
        check("不得抛 CircuitOpenError", False, "被误判成熔断")
    check("只调用 1 次（未重试）", calls["n"] == 1, f"calls={calls['n']}")
    f, open_until = state()
    check("失败计数仍为 0", f == 0, f"failures={f}")
    check("熔断未打开", open_until == 0.0)

    print("\n[2] 连续 6 只股票格式失败 → 仍不得熔断（事故现场复现）")
    reset()
    calls["n"] = 0
    for i in range(6):
        try:
            fmt_fail(f"00000{i}")
        except SourceFormatError:
            pass
        except CircuitOpenError as exc:
            check("不得熔断", False, f"第 {i + 1} 只就熔断：{exc}")
            break
    f, open_until = state()
    check("失败计数仍为 0", f == 0, f"failures={f}")
    check("熔断未打开（关键：不再误伤腾讯等其它源）", open_until == 0.0)
    check("调用次数 = 6（每只 1 次）", calls["n"] == 6, f"calls={calls['n']}")

    print("\n[3] 网络异常：保护机制不变（该重试、该熔断）")
    reset()
    calls["n"] = 0
    caught = None
    try:
        net_fail("600519")
    except Exception as exc:  # noqa: BLE001
        caught = exc
    check("重试满 3 次", calls["n"] == 3, f"calls={calls['n']}")
    f, open_until = state()
    check("累计 3 次失败", f == 3, f"failures={f}")
    check("未达阈值不熔断", open_until == 0.0)
    check("抛出最后一次真实异常", isinstance(caught, ConnectionError), type(caught).__name__)

    print("\n[4] 网络异常累计达阈值 → 必须熔断（保护不能被削弱）")
    reset()
    opened = False
    for i in range(3):
        try:
            net_fail(f"60051{i}")
        except CircuitOpenError:
            opened = True
            break
        except ConnectionError:
            pass
    check("达到阈值后熔断打开", opened, "未熔断")

    print("\n[5] 成功调用清零熔断状态")
    reset()
    with base._circuit_lock:
        base._circuit["failures"] = 3
        base._circuit["open_until"] = 0.0
    base._circuit_record_success()
    f, open_until = state()
    check("成功清零失败计数与窗口", f == 0 and open_until == 0.0)

    print(f"\n{'=' * 46}")
    if FAILS:
        print(f"❌ 回归失败 {len(FAILS)} 项：" + "、".join(FAILS))
        return 1
    print("✅ 熔断器回归全部通过（5 组 / 14 项断言）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
