"""
E6 第二档 · 乙案 6 条「状态注入」测试（Playwright，mock 布尔断言）

承接派单 `20260919-1439-dsh-claude-e6-tier2-impl.md`，6 条 = 我自己在
`20260918-1925` 分派表里判为**乙案**（坏掉时用户看到的是「错误结论」而非「错位布局」）
的那 6 条。断言**只依赖后端返回字段**（`status` / `is_trade_day` / 数组长度 / `frozen`），
**不依赖任何想象出来的 DOM**（豆包 12 个建议 selector 实测仅 1 个存在，见分派表 §四）。

6 条与锚点（锚点行号均已按 `frontend/src` 实测复核）：

  #3 tail-data-source-error    `TailPage.tsx:200`     `.tail-error-box` 可见 · 「宁可空仓」不可见
  #4 morning-not-trade-day     `MorningPage.tsx:155`  「今日非交易日」可见 · 「集合竞价尚未开始」不可见
  #5 tail-not-ready            `TailPage.tsx:243`     「未到尾盘选股时间」可见 · 「今日非交易日」不可见
  #6 watch-empty-watchlist     `WatchPage.tsx:89`     「暂无自选股」可见 · `.srow` 数据行 = 0
  #7 journal-empty-entries     `JournalPage.tsx:251`  「暂无日记」可见 · 「加载更多」不可见
  #8 risk-max-exposure         `RiskPage.tsx:352-356` 「今日已触发日内熔断」可见 · 「未熔断」不可见

每条都是**双向**断言：「该出现的可见」+「不该出现的不可见」（派单 §一-2）。
`--invert <name>` = **反例**：把该条首个断言期望翻转，**要求本轮整体 FAIL** ——
若翻转后仍 PASS，说明该断言恒真、没有区分力（`v1.8.19①` / `v1.8.19③`）。
6 条全部支持反例（超出派单「≥2 条」的要求）。

用法（前置见 `README.md` §二·A 一键隔离栈；缺任一项整轮归零）：
  E2E_TOKEN=e2e-token [BASE=http://localhost:5175] python frontend/e2e/mock_state_test.py
  E2E_TOKEN=e2e-token python frontend/e2e/mock_state_test.py --invert risk-max-exposure

与 `smoke_test.py` 的关系：本件 `import smoke_test` **只为复用**它的
`PLAYWRIGHT_BROWSERS_PATH` 兜底与 `BASE`/`E2E_TOKEN` 解析（那两行必须在 import
playwright 之前生效）；**不并进 smoke_test 的 CASES**，因为 smoke_test 有
「非交易日直接 SKIP 退出 0」的门 —— 本件全是 mock，**与真实交易日无关**，
并进去会被误 SKIP（假绿）。

退出码：0 = 6/6 PASS（或反例模式下达成本轮 FAIL）；1 = 有失败或反例未生效
"""
import json
import os
import sys
from re import compile as re_compile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
from smoke_test import BASE, E2E_TOKEN  # noqa: E402 —— 借其浏览器路径兜底与 BASE 解析

from playwright.sync_api import sync_playwright  # noqa: E402

# ---------------------------------------------------------------------------
# mock 载荷：字段名全部取自 `api/client.ts` 的 interface（出处已亲验，非臆造）
# 响应包络 = `{"code":0,"msg":"ok","data":<T>}`（`client.ts:1164-1171` 的 get<T>；
# `data === null` 会抛错，故空数组要写 `[]` 而不是 `null`）
# ---------------------------------------------------------------------------
_TAIL_BASE = {
    "date": "2026-09-19",
    "generated_at": "2026-09-19T14:30:00",
    "is_trade_day": True,
    "available_time": "14:30",
    "scanned": 0,
    "threshold": 70,
    "results": [],  # 页面会对 active.results 调 .map，缺了会抛 TypeError
    "stats": None,
}
_MORNING_BASE = {
    "date": "2026-09-19",
    "generated_at": "2026-09-19T09:26:00",
    "available_time": "9:25",
    "scanned": 0,
    "qualified": 0,
    "results": [],
    "suggestion_dist": {},
    "stats": None,
}
_WATCH_EMPTY = []
_JOURNAL_EMPTY = {
    "items": [],
    "stats": {
        "total": 0, "win_count": 0, "loss_count": 0, "win_rate": 0, "avg_pnl": 0,
        "total_pnl": 0, "best": 0, "worst": 0, "max_loss_streak": 0, "current_streak": 0,
    },
}
_RISK_DRAWDOWN = {
    "latest": {
        "trade_date": "2026-09-19", "equity": 968000, "daily_pnl_pct": -3.2,
        "peak_equity": 1100000, "drawdown_pct": -9.1,
    },
    "series": [],
    "status": {"daily_warn": True, "drawdown_warn": True},
    "thresholds": {"daily_loss": 2, "drawdown": 8},
    "alerts": [],
}
_RISK_INTRADAY = {
    "trade_date": "2026-09-19", "base_equity": 1000000, "current_equity": 968000,
    "day_pct": -3.2, "frozen": True, "threshold": 2,
}


def _env(data) -> dict:
    return {"code": 0, "msg": "ok", "data": data}


def _click_drawdown_tab(page) -> None:
    """RiskPage 默认 tab='dashboard'（`RiskPage.tsx:819`），熔断 banner 在『回撤预警』页 ⇒ 先点过去。"""
    page.get_by_role("button", name="回撤预警").click(timeout=10000)


# 「结论互斥」缺陷 —— 2026-09-19 R254 实测发现、R258 已修（派单 `20260919-1701` §二）：
# 现象（修前）：`TailPage.tsx:369-374`「入选个股（{active.results.length}）」结果面板挂在
# `{active && !loading && ...}`（原 `:252`）下，**没有 status 守卫** ⇒ `status='pending'` 时它与
# `:245` 的「⏰ 今日为交易日，但未到尾盘选股时间……**不生成"今日"选股**」**同时在屏**，
# 且结果区给出 `入选个股（0）今日无符合高门槛的个股 —— 宁可空仓` = **今日选股结论**。
# 两条结论互斥（一条说"没生成"，一条说"生成了、是空"）。
# 修法（R258 落刀）：把该块的前置条件由 `active && !loading` 收紧为
# `active && !loading && active.status !== 'pending'` —— 与同页 `data_source_error`
# 的处理（`:200` early return、同样不渲染今日结论）**取齐**：两处故障态口径一致。
# 依据（为什么统一到「不渲染」而非「去掉 pending 提示」）：`pending` 的语义是
# **当日选股尚未生成**，此时盘中「0 只」不是当日结论；若反过来删掉 `:245` 的提示，
# 用户会把盘中空结论误读成**当天最终结论** —— 那是更严重的一侧。
#
# 断言 spec 三型：`t:` 文本存在 · `c:` 选择器存在 · `n:` 选择器计数（期望为 int）
# 「存在」用 count()>0 判定而非 is_visible() —— 这 6 条的待断元素都是**条件渲染**
# （React 直接不挂载），存在性与可见性等价，count 更少抖动。
CASES = [
    {
        "name": "tail-data-source-error",
        "path": "/?view=tail",
        "mocks": [(re_compile(r"/api/v1/tail/screen"), _env({**_TAIL_BASE, "status": "data_source_error"}))],
        "asserts": [
            ("故障面板可见", "c:.tail-error-box", True),
            ("故障标题文案", "t:行情数据源暂时故障", True),
            ("不借用空仓结论", "t:宁可空仓", False),
        ],
    },
    {
        "name": "morning-not-trade-day",
        "path": "/?view=morning",
        "mocks": [(re_compile(r"/api/v1/morning/screen"), _env({**_MORNING_BASE, "is_trade_day": False, "status": "no_data"}))],
        "asserts": [
            ("非交易日提示可见", "t:今日非交易日", True),
            ("不出现竞价未开始", "t:集合竞价尚未开始", False),
        ],
    },
    {
        "name": "tail-not-ready",
        "path": "/?view=tail",
        "mocks": [(re_compile(r"/api/v1/tail/screen"), _env({**_TAIL_BASE, "status": "pending"}))],
        "asserts": [
            ("未到尾盘时间提示", "t:未到尾盘选股时间", True),
            # 双向的另一面：同一页 `is_trade_day=true` 与 `false` 出**不同**文案 ⇒
            # 若前端把 status 误读成 is_trade_day，这行会红
            ("不误报非交易日", "t:今日非交易日", False),
            # 双向断言的正题：pending 态**不得**给出当日选股结论（「宁可空仓」是结论文案）
            # —— 修前此条为红（缺陷实证），修后转绿（R258）
            ("不借用空仓结论", "t:宁可空仓", False),
            # 结果面板整体也不该在 pending 态出现（防止只藏文案、面板还在）
            ("结果面板不在屏", "t:入选个股", False),
        ],
    },
    {
        "name": "watch-empty-watchlist",
        "path": "/?view=watch",
        "mocks": [(re_compile(r"/api/v1/watchlist"), _env(_WATCH_EMPTY))],
        "asserts": [
            ("空态文案可见", "t:暂无自选股，输入代码添加", True),
            # `.srow.thead` 是表头、不是数据行 ⇒ 必须 `:not(.thead)`，否则恒为 1、断言永远 FAIL
            ("数据行 = 0", "n:.screener-table .srow:not(.thead)", 0),
        ],
    },
    {
        "name": "journal-empty-entries",
        "path": "/?view=journal",
        "mocks": [(re_compile(r"/api/v1/journal(\?|$)"), _env(_JOURNAL_EMPTY))],
        "asserts": [
            ("空态文案可见", "t:暂无日记。坚持记录才能复盘", True),
            # 「加载更多」只在 items.length > showCount 时挂载 ⇒ 空态下必须没有
            ("无加载更多按钮", "t:加载更多", False),
        ],
    },
    {
        "name": "risk-max-exposure",
        "path": "/?view=risk",
        "mocks": [
            (re_compile(r"/api/v1/risk/drawdown"), _env(_RISK_DRAWDOWN)),
            (re_compile(r"/api/v1/risk/intraday-status"), _env(_RISK_INTRADAY)),
        ],
        "action": _click_drawdown_tab,
        "asserts": [
            ("熔断横幅可见", "t:今日已触发日内熔断", True),
            ("状态标为已熔断", "t:已熔断，今日停止开新仓", True),
            ("不出现未熔断", "t:未熔断", False),
        ],
    },
]


def _probe(page, spec):
    """跑一条断言 spec，返回实测值（bool 或 int）。"""
    kind, _, target = spec.partition(":")
    if kind == "t":
        return page.get_by_text(target, exact=False).count() > 0
    if kind == "c":
        return page.locator(target).count() > 0
    if kind == "n":
        return page.locator(target).count()
    raise ValueError(f"未知 spec: {spec}")


def _fixture(payload):
    """造一个 route handler。

    必须用**工厂闭包**而不是 `lambda route, _p=payload:`：Playwright 是拿
    `(route, request)` **两个**位置参数回调的，那个默认参数会被 `request` 顶掉
    ⇒ `json.dumps(Request)` 报 `TypeError`，handler 静默失效、请求打回真实后端
    （首跑实测：6 条全超时）。只收一个参数才拿得到 payload。
    """
    def handler(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(payload, ensure_ascii=False),
        )
    return handler


def _run_case(page, case, invert: bool) -> tuple[bool, list[str]]:
    """跑一条场景。返回 (是否通过, 明细行)。"""
    page.unroute_all(behavior="ignoreErrors")
    for pattern, payload in case["mocks"]:
        page.route(pattern, _fixture(payload))

    lines: list[str] = []
    page.goto(BASE + case["path"], wait_until="domcontentloaded", timeout=30000)
    if case.get("action"):
        case["action"](page)
    # 等「该出现的第一条」出现，给 mock 后的 React 渲染留时间（等不到会走下面的 except）
    first_spec = case["asserts"][0][1]
    if first_spec.startswith("t:"):
        page.get_by_text(first_spec[2:], exact=False).first.wait_for(timeout=15000)
    else:
        page.locator(first_spec[2:]).first.wait_for(timeout=15000)

    passed = True
    for idx, (label, spec, expected) in enumerate(case["asserts"]):
        if invert and idx == 0:
            # 反例：把首个断言期望翻成「已知必假」
            expected = (not expected) if isinstance(expected, bool) else expected + 1
        got = _probe(page, spec)
        ok = got == expected
        passed = passed and ok
        lines.append(f"    {'✅' if ok else '❌'} {label}: 期望 {expected} / 实测 {got}")
    return passed, lines


def run(script_args: list[str]) -> int:
    invert_name = ""
    if "--invert" in script_args:
        i = script_args.index("--invert")
        if i + 1 >= len(script_args):
            print("❌ --invert 后要跟场景名")
            return 1
        invert_name = script_args[i + 1]
    names = [c["name"] for c in CASES]
    if invert_name and invert_name not in names:
        print(f"❌ 未知场景 {invert_name}；可选: {', '.join(names)}")
        return 1

    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        if E2E_TOKEN:
            page.add_init_script(f"localStorage.setItem('stockpulse_token', '{E2E_TOKEN}')")

        for case in CASES:
            if invert_name and case["name"] != invert_name:
                continue
            invert = bool(invert_name)
            tag = "反例" if invert else "正跑"
            try:
                passed, lines = _run_case(page, case, invert)
            except Exception as e:  # noqa: BLE001
                # 反例模式下「场景本身崩了」不算反例生效：反例要证的是**断言有区分力**，
                # 不是「页面挂了」——后者是另一种失败，混同会假绿。
                print(f"❌ {case['name']} [{tag}]: 执行异常 {e}")
                failures.append(f"{case['name']}: {e}")
                continue

            if invert:
                # 反例达标条件 = 本轮**必须 FAIL**（翻转后仍 PASS ⇒ 断言恒真、无区分力）
                print(f"{'✅' if not passed else '❌'} {case['name']} [反例]: "
                      f"{'断言有区分力（翻转后如期 FAIL）' if not passed else '⚠ 翻转后仍 PASS ⇒ 该断言恒真、无区分力'}")
                for line in lines:
                    print(line)
                if passed:
                    failures.append(f"{case['name']}: 反例未生效（翻转后仍 PASS）")
            else:
                print(f"{'✅' if passed else '❌'} {case['name']}: "
                      f"{'PASS' if passed else 'FAIL'}")
                for line in lines:
                    print(line)
                if not passed:
                    failures.append(case["name"])

        browser.close()

    print()
    if invert_name:
        print(f"反例模式（{invert_name}）：{'反例通过 ✅' if not failures else '反例未通过 ❌'}")
        return 1 if failures else 0
    if failures:
        print(f"共 {len(failures)} 条失败: {failures}")
        return 1
    print(f"{len(CASES)} 条状态注入全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
