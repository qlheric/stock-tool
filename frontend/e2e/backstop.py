"""
E3 三线仪表盘 · Backstop 视觉回归基线（设计稿 §六，engine=playwright）

落地口径（豆包设计稿 2026-09-08-e3-dashboard-design-doubao.md §六，BackstopJS 语义等价）：
- 复用 Python Playwright，不引 npm 依赖（项目铁律：前端 E2E 不引 npm 包）；
- 全页面基线：18 个主路由 + 主页（设计稿「24 页」为 9-05 草案名义值，实际主路由 18 个，
  以项目实际清单为准，见 §6.1「具体路由以项目实际清单为准」），整页 viewport 1440；
- E3 四态组件级场景：all-pass / near / fail / insufficient，用 page.route 拦截
  mock `line-progress` 接口（数据字段对齐设计稿 §五 targets：win_rate/payoff/avg_ret/
  n/insufficient/targets.win_rate_target 等），组件级聚焦 selector `.e3-dashboard`；
- 320 / 768 / 1440 三视口跑 home + E3 面板页（report）；
- 阈值分层：静态组件 misMatchThreshold=0.1% / 动态区 1.0%；readySelector（等图表节点）
  + delay（等 300ms 动画完成）；
- 比对用浏览器 canvas 像素 diff（纯 JS 实现 BackstopJS 的 misMatchThreshold 语义，
  零额外依赖，等价 pixelmatch 的「差异像素占比」口径）。

用法（前置：隔离后端 8766 + 前端 dev server 5175 已起，同 smoke_test.py）：
  E2E_TOKEN=e2e-token python frontend/e2e/backstop.py            # 采集基线 → baseline/
  E2E_TOKEN=e2e-token python frontend/e2e/backstop.py --mode test  # 重采集 + 比对 → test_report
  E2E_FORCE_TRADE_DAY=1 ... --mode test --only page-1440-home      # 对照：人为置 is_trade_day=True

requiresTradeDay（R270 · 派单 `20260919-1758` 裁定 ④）：声明该语义的场景在**非交易日**
落 `skipped: non-trading-day`（显式 SKIP），**不落**超时 FAIL，且不进 `failures`、
不影响退出码 —— 判据取 `GET /api/v1/market/overview` 的 `data.is_trade_day`（与页面同源）。

退出码：0 = 通过（test 模式：所有场景 mismatch ≤ 阈值）；1 = 有失败
"""
import base64
import json
import os
import struct
import sys
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("BACKSTOP_BASE", "http://localhost:5175")
E2E_TOKEN = os.environ.get("E2E_TOKEN", "e2e-token")
OUT_DIR = Path(__file__).resolve().parent / "backstop"
BASE_DIR = OUT_DIR / "baseline"
CURRENT_DIR = OUT_DIR / "current"
MANIFEST = OUT_DIR / "manifest.json"

# 单页沉降延时（ms）：> 300ms 动画（设计稿 §6.4），略放宽到 1200ms 覆盖数据加载
SETTLE_MS = 1200

# ============ 全页面基线场景（18 主路由 + 主页，整页 1440） ============
# threshold: 0.1 = 静态组件；1.0 = 动态区（实时行情/时间戳/实时快照）
# 主路由 view 值对齐 App.tsx 的 ?view= 直达参数；readySelector 子页统一用「← 大盘」顶栏
# （所有子页 stock-topbar 均有，稳定且证明页面壳已渲染），主页用「市场情绪周期」。
FULL_PAGES = [
    # (name, url, ready_selector, threshold)
    ("home", "/", "市场情绪周期", 1.0),
    ("screener", "/?view=screener", "← 大盘", 0.1),
    ("alerts", "/?view=alerts", "← 大盘", 0.1),
    ("backtest", "/?view=backtest", "← 大盘", 0.1),
    ("report", "/?view=report", "← 大盘", 1.0),
    ("watch", "/?view=watch", "← 大盘", 0.1),
    ("sim", "/?view=sim", "← 大盘", 0.1),
    ("morning", "/?view=morning", "← 大盘", 1.0),
    ("tail", "/?view=tail", "← 大盘", 1.0),
    ("dragon", "/?view=dragon", "← 大盘", 1.0),
    ("rebound", "/?view=rebound", "← 大盘", 1.0),
    ("etf", "/?view=etf", "← 大盘", 1.0),
    ("risk", "/?view=risk", "← 大盘", 0.1),
    ("struct", "/?view=struct", "← 大盘", 1.0),
    ("trap", "/?view=trap", "← 大盘", 1.0),
    ("knowledge", "/?view=knowledge", "← 大盘", 0.1),
    ("journal", "/?view=journal", "← 大盘", 0.1),
    ("stockcard", "/?view=stockcard", "← 大盘", 0.1),
]

# 三视口跑 home + report（E3 面板页），整页
VIEWPORT_PAGES = [("home", "/", "市场情绪周期", 1.0), ("report", "/?view=report", "← 大盘", 1.0)]
VIEWPORTS = [320, 768, 1440]

# ============ E6 场景扩容 · 第一档 3 条（DSH 派单 20260918-1733 §一） ============
# readySelector **一律按实测 DOM 取**（豆包建议的 `.home-dashboard` / `.stock-list` 经源码 grep
# 与真实页面双证均不存在，2026-09-18 R228）；字段口径对齐现有 manifest：viewport 用数字、
# type 用 `full-page`。threshold 取 1.0（动态区口径，同现有 home/report —— 两页均含实时行情）。
#   (scenario, url, viewport, ready_selector, threshold, click_before_wait)
E6_SCENARIOS = [
    # 豆包建议 .home-dashboard → 实取 .home-grid（主页主网格，1440 实测 1064x816）
    ("home-dashboard", "/", 1440, ".home-grid", 1.0, None),
    # 豆包建议 .stock-list → 实取 .screen-result-list；该容器**默认不渲染**（空态是 .empty-state），
    # 故须先点「开始选股」——实测点击→列表 48.75 s
    ("screener-list-loaded", "/?view=screener", 1440, ".screen-result-list", 1.0, ".run-btn"),
    # 同 home（320 视口）；豆包标注「同 home」，实测同一容器 .home-grid 在 320 亦存在
    ("home-mobile-320", "/", 320, ".home-grid", 1.0, None),
    # ---- E6 第二档 · 甲案 2 条（DSH 派单 `20260919-1701` §一 · 2026-09-19 R258）----
    # 两条都要**注入载荷**才判得出（乙案的 mock 布尔断言对它们无区分力），故走状态注入路径。
    # readySelector 取**注入后必现**的最窄锚点；viewport 一律 1440（#9 若取 320，
    # `.screener-table{overflow-x:auto}`（`utilities.css` 的 `@media (max-width:640px)`）
    # 会把溢出吸收成假绿 —— 见 ⑨ 视口写进 manifest）。
    ("struct-long-name", "/?view=struct", 1440, ".screener-table .srow:not(.thead)", 1.0, None),
    ("report-table-5000-rows", "/?view=report", 1440, "今日信号", 1.0, None),
]


def _targets(line: str, wr_target: float, ok_win=False, ok_payoff=False, ok_er=False,
             passed=0, all_passed=False) -> dict:
    """按 evolution_service.evaluate_line 的 targets 返回结构造 mock（字段对齐 client.ts LineTargets）。"""
    return {
        "line": line,
        "win_rate_target": wr_target,
        "payoff_target": 1.5,
        "er_target": 0.0,
        "win_rate_ok": ok_win,
        "payoff_ok": ok_payoff,
        "er_ok": ok_er,
        "passed": passed,
        "all_passed": all_passed,
    }


def _line(line: str, label: str, n: int, win_rate, payoff, avg_ret, passed, all_passed,
          wr_target: float, insufficient=False) -> dict:
    """单条达标线（LineProgress 形状，对齐 client.ts LineProgress）。"""
    return {
        "line": line, "label": label, "n": n, "insufficient": insufficient,
        "win_rate": win_rate, "payoff": payoff, "avg_ret": avg_ret,
        "passed": passed, "all_passed": all_passed,
        "targets": _targets(
            line, wr_target,
            ok_win=(not insufficient and win_rate is not None and win_rate >= wr_target),
            ok_payoff=(not insufficient and payoff is not None and payoff > 1.5),
            ok_er=(not insufficient and avg_ret is not None and avg_ret > 0),
            passed=passed, all_passed=all_passed,
        ),
    }


# E3 四态 mock 数据（设计稿 §四：pass 金 / near 警示金 / fail 红 / insufficient 灰）
E3_STATES = {
    "all-pass": [
        _line("short", "⚡ 短线客", 80, 55.0, 1.8, 2.5, 3, True, 50.0),
        _line("mid", "📈 波段客", 60, 48.0, 1.7, 2.0, 3, True, 45.0),
        _line("long", "🏦 长线客", 50, 43.0, 1.6, 1.5, 3, True, 40.0),
    ],
    "near": [
        _line("short", "⚡ 短线客", 80, 47.0, 1.6, 1.0, 2, False, 50.0),  # 距 50% 差 3pp < 5 → near
        _line("mid", "📈 波段客", 60, 48.0, 1.7, 2.0, 3, True, 45.0),
        _line("long", "🏦 长线客", 50, 43.0, 1.6, 1.5, 3, True, 40.0),
    ],
    "fail": [
        _line("short", "⚡ 短线客", 80, 42.0, 1.2, -0.5, 0, False, 50.0),  # 距 50% 差 8pp ≥ 5 → fail
        _line("mid", "📈 波段客", 60, 46.0, 1.6, 1.0, 3, True, 45.0),
        _line("long", "🏦 长线客", 50, 41.0, 1.7, 1.2, 3, True, 40.0),
    ],
    "insufficient": [
        _line("short", "⚡ 短线客", 5, None, None, None, 0, False, 50.0, insufficient=True),
        _line("mid", "📈 波段客", 5, None, None, None, 0, False, 45.0, insufficient=True),
        _line("long", "🏦 长线客", 5, None, None, None, 0, False, 40.0, insufficient=True),
    ],
}

# 报告页最小可用复盘（供 E3 四态场景：dailyReport 必须返回有效 report，否则 ReportPage
# 提前 return 渲染「报告生成失败」，E3 面板根本不会挂载）
_MIN_REPORT = {
    "date": "2026-09-09",
    "generated_at": "2026-09-09T16:30:00",
    "is_ready": True,
    "market": None,
    "signals": [],
    "watch": [],
    "strategy_stats": [],
}


def _json_resp(obj: dict) -> dict:
    return {
        "status": 200,
        "content_type": "application/json",
        "body": json.dumps(obj, ensure_ascii=False),
    }


def _install_e3_routes(page, state_data: list[dict]) -> None:
    """E3 四态：拦截 line-progress 返 mock 态；关掉报告页其余辅助接口（保持截图聚焦 E3 面板）。"""
    def _line_progress(route):
        route.fulfill(**_json_resp({"code": 0, "msg": "ok", "data": state_data}))

    def _daily(route):
        route.fulfill(**_json_resp({"code": 0, "msg": "ok", "data": _MIN_REPORT}))

    def _off(route):
        route.fulfill(**_json_resp({"code": 1, "msg": "mocked-off", "data": None}))

    page.route("**/api/v1/evolution/line-progress", _line_progress)
    # ⚠ **v2 必须一起拦**（2026-09-19 R263 实测踩中，病灶 = 静默型失效 `v1.8.19③`）：
    # `E3Dashboard.tsx:520` 是 **v2 优先**（`d.lines.length > 0` 即 return，永不回落 v1）
    # ⇒ 只拦 v1 时 mock 是**死代码**：四态页面全渲染**冻结库真实数据**，
    # 实测四张基线 png **md5 全同 `bfce4314…`**（`e3-all-pass/near/fail/insufficient`）
    # ⇒ **零区分力**（E3 状态配色回归必全绿）。此处返回空 lines 逼其走 v1 回落分支（代码自带路径）。
    # 天花板：基线覆盖的是 v1→v2 映射后的 `LineCard` 渲染，**不覆盖 v2 取数本身**。
    page.route("**/api/v1/evolution/line-progress-v2", _off)
    page.route("**/api/v1/reports/daily", _daily)
    page.route("**/api/v1/reports/forecast", _off)
    page.route("**/api/v1/evolution/dashboard", _off)
    page.route("**/api/v1/evolution/master", _off)
    page.route("**/api/v1/morning/stats", _off)
    page.route("**/api/v1/morning/day", _off)


# ===========================================================================
# E6 甲案 2 条 · 状态注入路径（DSH 派单 `20260919-1701` §一 · 2026-09-19 R258）
#
# ⚠ **落地必须同时改「采集侧」与「复采侧」两处**：只改 `E6_SCENARIOS` 而不装 mock，
#   会出现「基线图是注入态、回归图是真实态」⇒ 像素 diff 必然爆表；且它是**静默**的
#   —— 采集那轮全绿，问题只在下一轮回归才炸，炸出来的样子还像「页面真的变了」
#   （`v1.8.19③`「静默型失效比误报危险一个量级」）。故：`capture()` 与
#   `_capture_for_test()` 都按场景名查同一张 `E6_MOCKS` 表。
# ===========================================================================

# #9 的注入载荷（实测标定，2026-09-19 R258）：
#   纯中文长名 22 字 ⇒ `.sname` scrollWidth == clientWidth（**CJK 可在任意字符处换行**）
#   ⇒ 「横向溢出」判据恒真、**零区分力**（`v1.8.19①`）；
#   中文 + 30 字**无空格 ASCII 串** ⇒ 实测溢出 281 px，判据才有区分力。
#   故注入用后者；前者留作**阳性对照**（「已知不该溢出」的输入，见 `_e6_assert_struct_long_name`）。
_LONG_NAME_CJK = "超长测试股票名称甲乙丙丁戊己庚辛壬癸子丑寅卯"
_LONG_NAME_ASCII = "超长测试股票名称甲乙丙X" + "W" * 30

# #10 的超长图处置：5000 行整页高 **287,930 px**（R258 实测），远超 Chromium 单图上限
# （约 16384 px）⇒ `full_page=True` 会被**截断或缩放**，**基线自身失真**、此后所有回归
# 都建在失真基线上。处置 = **限高截图**：只截「今日信号」表容器、高度上限 2000 px
# （保判别力上限；代价 = 只保首屏，显式接受 —— 整表渲染的判据由 DOM 断言承担）。
_E6_REPORT_ROWS = 5000
_E6_CLIP_MAX_H = 2000
_SIG_BASE = 600000


def _sig_symbol(i: int) -> str:
    return f"{_SIG_BASE + i}.SH"


def _png_size(path) -> tuple:
    """读 PNG 的 IHDR 拿 (宽, 高) —— 用来核对「盘上那张图真的是我以为的那张」。"""
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def _mock_env(data):
    """造一个恒返回 `{code:0,msg:'ok',data}` 的 route handler。

    必须用**工厂闭包**（handler 只收一个参数）：Playwright 以 `(route, request)` **两个**
    位置参数回调，写 `lambda route, _p=data:` 时那个默认参数会被 `request` 顶掉 ⇒
    handler 静默失效、请求打回真实后端（2026-09-19 R254 实测：症状是全部超时，且不报
    handler 自身的错）。已登记进 `e2e/README.md` 坑 #74。
    """
    def handler(route):
        route.fulfill(**_json_resp({"code": 0, "msg": "ok", "data": data}))
    return handler


def _e6_lhb_payload(name: str, n: int = 3) -> dict:
    """龙虎榜 mock 载荷（字段对齐 `client.ts` 的 `LhbData` / `LhbStockRow`）。"""
    return {
        "days": 5, "trade_dates": ["2026-09-19"],
        "stocks": [{
            "symbol": "600000.SH", "name": name, "trade_date": "2026-09-19",
            "close": 12.34, "pct_chg": 5.6, "lhb_net": 12345678.0, "lhb_buy": 2e7,
            "lhb_sell": 7654322.0, "market_amount": 1.0, "net_ratio": 0.1,
            "amount_ratio": 0.2, "turnover_rate": 3.0, "float_mv": 1e9,
            "interpret": "机构净买", "reasons": ["日涨幅偏离值达7%"],
        } for _ in range(n)],
        "institutions": [], "seats": [], "seat_disclaimer": "",
    }


_LHB_STATS_EMPTY = {"days": 60, "stats": {"overall": None, "net_buy": None,
                                         "net_sell": None, "institution": None}}


def _e6_report_payload(n: int) -> dict:
    """复盘 mock 载荷（字段对齐 `client.ts` 的 `DailyReport`；`signals` 为 5000 行源）。"""
    return {
        "date": "2026-09-19", "generated_at": "2026-09-19T16:30:00", "is_ready": True,
        "market": None, "watch": [], "strategy_stats": [],
        "signals": [{
            "ts_code": _sig_symbol(i), "symbol": _sig_symbol(i),
            "name": f"测试股{i:04d}", "weight": 1.0, "direction": "buy",
            "refine_score": 80, "trend_label": "多头", "trend": "up",
            "reasons": ["理由A", "理由B"], "hits": ["理由A"],
        } for i in range(n)],
    }


def _install_struct_long_name(page, name: str = _LONG_NAME_ASCII) -> None:
    """#9 注入：龙虎榜返回超长股票名。只挂本 tab 用到的两个接口（该 tab 懒加载）⇒ 载荷面最小。"""
    page.route("**/api/v1/market-struct/lhb?*", _mock_env(_e6_lhb_payload(name)))
    page.route("**/api/v1/market-struct/lhb-stats*", _mock_env(_LHB_STATS_EMPTY))


def _install_report_5000(page) -> None:
    """#10 注入：复盘返回 5000 条 signals。

    同批把报告页其余辅助接口**关掉**（`code=1` ⇒ 页面各自 `.catch(() => undefined)`）——
    否则它们打真实后端、随库内容变化 ⇒ 基线图**不确定**、回归全是噪声假红。
    """
    page.route("**/api/v1/reports/daily*", _mock_env(_e6_report_payload(_E6_REPORT_ROWS)))
    for pat in ("**/api/v1/reports/forecast", "**/api/v1/evolution/dashboard",
                "**/api/v1/evolution/master", "**/api/v1/morning/stats",
                "**/api/v1/morning/day"):
        page.route(pat, _mock_env(None))


E6_MOCKS = {
    "struct-long-name": _install_struct_long_name,
    "report-table-5000-rows": _install_report_5000,
}

# 截图口径（None = 整页 `full_page=True`）；#10 见 `_E6_CLIP_MAX_H` 说明
E6_SHOT = {
    "report-table-5000-rows": {"panelTitle": "今日信号", "selector": ".screener-table",
                               "maxHeight": _E6_CLIP_MAX_H},
}

# ---------------------------------------------------------------------------
# 甲案的**真判据**是 DOM 断言，不是像素基线
# —— `v1.8.26②` 问三：「该出现而未出现」像素基线**天然漏报**（截图只延展纵向，
#    整页横向溢出根本截不到）；#10 的 5000 行整表更是超出单图上限。
#    故像素基线只作「看」的兜底与回归，逐条判 PASS/FAIL 由断言承担。
# ---------------------------------------------------------------------------
_OVERFLOW_JS = """
() => {
  const cell = document.querySelector('.screener-table .srow:not(.thead) .sname');
  const doc = document.documentElement;
  return {
    cell: cell ? cell.scrollWidth - cell.clientWidth : null,
    page: doc.scrollWidth - doc.clientWidth,
    text: cell ? cell.textContent : null,
  };
}
"""

_REPORT_JS = """
() => {
  const panel = [...document.querySelectorAll('.panel')]
    .find((p) => p.textContent.includes('今日信号'));
  if (!panel) return {found: false};
  const rows = panel.querySelectorAll('.screener-table .srow:not(.thead)');
  return {
    found: true, rows: rows.length,
    first: rows[0] ? rows[0].textContent : null,
    last: rows.length ? rows[rows.length - 1].textContent : null,
  };
}
"""


def _e6_assert_struct_long_name(browser, page) -> list:
    """#9 判据：长名把**单元格**撑破，且整页仍**不出现横向滚动条**。

    取值口径（均为 R258 实测标定，不是推断）：
      · 真判据 = `.sname` 单元格 `scrollWidth > clientWidth` ——「长名撑破行内」正是本条要证的事。
      · `.srow` / `.screener-table` 实测 `scrollWidth == clientWidth` **恒成立**（溢出被单元格
        吸收、不向上传导）⇒ 拿它们做判据同样是恒真、无区分力，故**不用**。
      · 票面判据「页面不得出现横向滚动条」保留，但只作**兜底**：实测三种载荷下整页溢出恒为 0，
        单独用它**零区分力**，仅防「将来有人放开 overflow、溢出传导到整页」。
      · **阳性对照**（`v1.8.19③`）：同批跑一次**纯中文**载荷并断言溢出 == 0 ——
        两条方向相反的读数一起出，才证明这个量具真的在量东西（反例测试 `v1.8.19①`）。
    """
    m = page.evaluate(_OVERFLOW_JS)
    rows = [
        ("①注入生效（单元格文本含超长名）", bool(m["text"]) and _LONG_NAME_ASCII in m["text"],
         f"文本={ (m['text'] or '')[:24] }…"),
        ("②单元格被撑破（.sname sw > cw）", m["cell"] is not None and m["cell"] > 0,
         f"溢出 {m['cell']} px"),
        ("③整页无横向滚动条（兜底）", m["page"] <= 1, f"整页溢出 {m['page']} px"),
    ]
    ctl = _new_page(browser, 1440)
    try:
        _install_struct_long_name(ctl, _LONG_NAME_CJK)
        _goto(ctl, "/?view=struct", ".screener-table .srow:not(.thead)")
        mc = ctl.evaluate(_OVERFLOW_JS)
        rows.append(("④阳性对照·纯中文名不该溢出", mc["cell"] == 0,
                     f"溢出 {mc['cell']} px（对照文本 {len(_LONG_NAME_CJK)} 字）"))
    finally:
        ctl.close()
    return rows


def _e6_assert_report_5000(browser, page) -> list:
    """#10 判据：5000 行**首末行均在 DOM**（防将来加分页 / 虚拟滚动把行悄悄吞掉）+ 行数守恒。"""
    m = page.evaluate(_REPORT_JS)
    if not m["found"]:
        return [("①今日信号面板在场", False, "未找到面板")]
    first_sym, last_sym = _sig_symbol(0), _sig_symbol(_E6_REPORT_ROWS - 1)
    return [
        ("①面板在场且行数 = 5000", m["rows"] == _E6_REPORT_ROWS, f"实测 {m['rows']} 行"),
        ("②首行渲染（第 1 条）", bool(m["first"]) and first_sym in m["first"],
         f"{first_sym} in 首行"),
        ("③末行渲染（第 5000 条）", bool(m["last"]) and last_sym in m["last"],
         f"{last_sym} in 末行"),
        # 阳性对照：一个**不存在**的代码必须 0 命中，否则上面的「in」判据可能在瞎命中
        ("④阳性对照·不存在的代码 0 命中",
         not (m["first"] and m["last"] and "999999.SZ" in (m["first"] + m["last"])),
         "999999.SZ 未出现"),
    ]


E6_ASSERTS = {
    "struct-long-name": _e6_assert_struct_long_name,
    "report-table-5000-rows": _e6_assert_report_5000,
}


def _screenshot(page, path, shot) -> None:
    """按场景截图：`shot=None` ⇒ 整页；否则限高截到指定容器（#10 的超长图处置）。

    ⚠ `clip` **必须配 `full_page=True`**：只给 `clip` 时 Playwright 会把裁剪框与**视口**
    求交（实测 R258：表在 y=861、视口 900 ⇒ 只截到 39 px 的表头，全表丢失，且**不报错**）。
    带上 `full_page=True` 后才是「整页渲染 + 按页面坐标裁剪」。
    """
    if not shot:
        page.screenshot(path=str(path), full_page=True)
        return
    panel = page.locator(".panel", has_text=shot["panelTitle"]).first
    el = panel.locator(shot["selector"]).first
    box = el.bounding_box()
    want_h = min(box["height"], shot["maxHeight"])
    page.screenshot(path=str(path), full_page=True, clip={
        "x": box["x"], "y": box["y"], "width": box["width"], "height": want_h,
    })
    # 写后断言（`v1.8.19①`）：**像素基线自己也要被核**。上面那个视口裁剪坑的可怕之处在于
    # 「DOM 断言全绿 + 像素比对 0.000% 通过」，而盘上的 `.png` 只有一个表头 ——
    # 也就是说：**断言对了、基线是垃圾**，而没有任何一条判据在看基线本身。
    got = _png_size(path)
    want = (round(box["width"]), round(want_h))
    if got != want:
        raise RuntimeError(f"限高截图尺寸不符：期望 {want}、实测 {got}（见 `_screenshot` 的视口裁剪坑）")


def _new_page(browser, viewport: int) -> "Page":
    ctx = browser.new_context(viewport={"width": viewport, "height": 900})
    page = ctx.new_page()
    page.add_init_script(f"localStorage.setItem('stockpulse_token', '{E2E_TOKEN}')")
    return page


# 需「先点击再等」的场景，等待上限放宽：实测 screener 点「开始选股」→ 结果列表 48.75 s
# （2026-09-18 R228 实测，扫描 5508 只）；默认 45 s 会被真跑超时
CLICK_WAIT_TIMEOUT_MS = 180000


def _sel(ready_selector: str) -> str:
    """readySelector 兼容两种写法（不破坏既有 23 条口径）：
    以 `.` / `#` / `[` 开头 ⇒ 按 CSS 选择器；其余 ⇒ 按可见文本（`text=` 前缀）。
    """
    return (ready_selector if ready_selector.startswith((".", "#", "["))
            else f"text={ready_selector}")


def _goto(page, url: str, ready_selector: str, timeout_ms: int = 45000,
          click_sel: str = None) -> None:
    # 主页有 2s 实时轮询，networkidle 永不满足（smoke_test.py 同款坑），用 domcontentloaded + 等特征文本
    page.goto(BASE + url, wait_until="domcontentloaded", timeout=timeout_ms)
    wait_ms = timeout_ms
    if click_sel:
        # 部分场景的状态默认不渲染（screener 结果列表默认是空态），须先触发交互
        page.locator(click_sel).first.click()
        wait_ms = CLICK_WAIT_TIMEOUT_MS
    page.wait_for_selector(_sel(ready_selector), timeout=wait_ms)
    page.wait_for_timeout(SETTLE_MS)


def _pixel_diff(browser, base_path: Path, current_path: Path, tolerance: int = 30) -> dict:
    """浏览器 canvas 像素 diff：返回 mismatch 占比（等价 BackstopJS misMatchThreshold 口径）。"""
    b64a = base64.b64encode(base_path.read_bytes()).decode()
    b64b = base64.b64encode(current_path.read_bytes()).decode()
    page = browser.new_page()
    try:
        return page.evaluate(
            """async ([a, b, tol]) => {
              const load = (src) => new Promise((res, rej) => {
                const img = new Image();
                img.onload = () => res(img);
                img.onerror = rej;
                img.src = 'data:image/png;base64,' + src;
              });
              const [ia, ib] = await Promise.all([load(a), load(b)]);
              if (ia.width !== ib.width || ia.height !== ib.height) return {sameDims: false, mismatch: 1.0};
              const cv = document.createElement('canvas');
              cv.width = ia.width; cv.height = ia.height;
              const ctx = cv.getContext('2d');
              ctx.drawImage(ia, 0, 0); const da = ctx.getImageData(0, 0, ia.width, ia.height).data;
              ctx.drawImage(ib, 0, 0); const db = ctx.getImageData(0, 0, ib.width, ib.height).data;
              let diff = 0;
              for (let i = 0; i < da.length; i += 4) {
                if (Math.abs(da[i]-db[i]) + Math.abs(da[i+1]-db[i+1]) + Math.abs(da[i+2]-db[i+2]) > tol) diff++;
              }
              return {sameDims: true, mismatch: diff / (da.length / 4)};
            }""",
            [b64a, b64b, tolerance],
        )
    finally:
        page.close()


def _want(scenario: str, only: str) -> bool:
    """场景名是否命中 `--only` 前缀过滤（`only=None` ⇒ 全要）。"""
    return not only or scenario.startswith(only)


def _frozen_state() -> str:
    """当前栈的「冻结态标识」（R263 · 派单 `20260919-1758` 第二段 · 甲案）。

    值 = 环境变量 `E2E_FROZEN_STATE`，由冻结脚本（`freeze_e2e_db.py`）生成并在起栈前导出，
    形如 `e6-frozen.db@3f9a1c2b7d40`（母本文件名 + 母本内容 md5 前 12 位）。
    未设置 ⇒ `unfrozen`（旧基线在 test 侧会当场报红 —— 这正是要防的「冻了个新的、基线还是旧的」）。
    """
    return os.environ.get("E2E_FROZEN_STATE") or "unfrozen"


# ===========================================================================
# 交易日语义（R270 · DSH 派单 `20260919-1758` 裁定 ④）
#
# 病灶：首页 `MarketOverview.tsx:829` 是 `{overview && !nonTrading && …}`，而
# `nonTrading = overview.is_trade_day === false`（`:524`）⇒ **非交易日整段不挂载**，
# 其锚点「市场情绪周期」（`EmotionPanel`，`:173`）**不存在** ⇒ 等它必然 45 s 超时。
# 那是**假失败**：页面没坏、像素比对根本没发生，却记成 FAIL 污染回归信号
# （`v1.8.19③` 家族：把「环境不满足」与「真坏了」混成同一种读数）。
# ⇒ 非交易日落**显式 SKIP**、不得落 FAIL；SKIP 与 FAIL 在统计里是**两种东西**（裁定 ④ 原文）。
# ===========================================================================

# 声明了「交易日前提」的场景（唯一真源；采集侧据此盖章进 manifest）。
# 回归侧读 manifest 的 `requiresTradeDay` 字段，缺字段时回落本常量（防「漏盖章 ⇒ 语义静默消失」）。
TRADE_DAY_SCENARIOS = {
    "page-1440-home", "viewport-320-home", "viewport-768-home", "viewport-1440-home",
}
TRADE_DAY_SKIP_TAG = "non-trading-day"


def _forced_trade_day() -> bool:
    """对照开关（裁定 ④ 要求的对照）：把 `is_trade_day` 人为置 True。"""
    return os.environ.get("E2E_FORCE_TRADE_DAY") == "1"


def _get_json(path: str, timeout: int = 20):
    """GET 一个后端接口（走 `BASE` = 浏览器同源的 vite dev server）—— 判据取数用。"""
    req = urllib.request.Request(BASE + path,
                                 headers={"Authorization": f"Bearer {E2E_TOKEN}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _trade_day_state() -> tuple:
    """当日是否交易日 ⇒ `(True / False / None, 说明)`。

    判据**与页面同源**：`GET /api/v1/market/overview` 的 `data.is_trade_day` —— 页面
    `MarketOverview.tsx:524` 判 `nonTrading` 用的就是同一个字段；**不自己算日历**
    （两份日历必然漂移，`v1.8.19①` 那类「量具与被测量不是一回事」）。

    `None` = 读不到（栈没起 / 接口异常）⇒ 调用方**不得 SKIP**：宁可照常比对报红，
    也不许把「栈坏了」伪装成「非交易日，跳过」。误报比漏报安全。
    """
    if _forced_trade_day():
        return True, "E2E_FORCE_TRADE_DAY=1（人为置 True · 对照用）"
    try:
        data = (_get_json("/api/v1/market/overview") or {}).get("data") or {}
        v = data.get("is_trade_day")
        if v is None:
            return None, "接口无 is_trade_day 字段 ⇒ 未知"
        return bool(v), f"is_trade_day={v}（trade_date={data.get('trade_date')}）"
    except Exception as e:  # noqa: BLE001
        return None, f"读数失败:{type(e).__name__}: {e} ⇒ 未知"


def _needs_trade_day(item: dict) -> bool:
    """条目是否声明「交易日前提」：manifest 字段 `requiresTradeDay`（缺则回落常量）。"""
    return bool(item.get("requiresTradeDay")) or item["scenario"] in TRADE_DAY_SCENARIOS


def _install_forced_trade_day(page) -> None:
    """**对照专用**：把页面侧的 `is_trade_day` 也人为改成 True。

    只翻这一个字段，其余（指数 / 温度计 / 涨跌分布 / 情绪）全部取**实时真值** ⇒
    人工造成的差异只有 trade-day 一项，对照读数才归因得干净。
    没有这一步，对照跑到仍会是 45 s 超时（页面照样不挂载），就证不出「**回到正常像素比对**」。
    """
    data = (_get_json("/api/v1/market/overview") or {}).get("data") or {}
    data["is_trade_day"] = True
    page.route("**/api/v1/market/overview*", _mock_env(data))
    emo = (_get_json("/api/v1/emotion/today") or {}).get("data")
    if emo:
        page.route("**/api/v1/emotion/today*", _mock_env(emo))


def audit_baseline_index(manifest: list[dict]) -> tuple[list[str], str]:
    """索引-盘面对账（DSH 派单 `20260919-1758` §二② 硬判据）。

    等式：`baseline\\*.png` 盘上件数 == `manifest.json` 索引条数。
    孤儿图（盘上有、索引无）**永不参与回归**（`test()` 遍历 manifest）⇒ 属静默型失效。
    此前这一条只写在 `capture()` 的注释里 ⇒ 实测漏了 5 张（2026-09-19 R263 定性：场景仍在、
    采集侧抛异常只记 failures 不写索引，旧图原地留档）⇒ 本函数把它升级为**运行期断言**。
    返回 (失败列表, 等式读数行)。
    """
    on_disk = {p.name for p in BASE_DIR.glob("*.png")}
    indexed = {it["file"] for it in manifest}
    orphans = sorted(on_disk - indexed)
    missing = sorted(indexed - on_disk)
    eq = len(on_disk) == len(indexed)
    line = (f"索引-盘面对账：盘上 {len(on_disk)} 件 == manifest {len(indexed)} 条 ⇒ "
            f"{'等式成立 ✅' if eq else '等式不成立 ❌'}")
    fails = [f"孤儿基线图 {f}: 盘上有、manifest 无索引 ⇒ 永不参与回归（v1.8.19③ 静默型失效）"
             for f in orphans]
    fails += [f"基线图缺失 {f}: manifest 有索引、盘上无文件" for f in missing]
    return fails, line


def _audit_selftest() -> int:
    """反例测试（`v1.8.19①`）：给 audit 喂一个「已知必假」的输入（删掉一条索引）⇒ 必须报孤儿。

    仍 PASS ⇒ 该判据无区分力、当场废弃。返回进程退出码。
    """
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    fails, line = audit_baseline_index(manifest)
    print(f"  当前 manifest：{line}")
    bad = manifest[1:]  # 已知必假：少了第 1 条的索引，其 png 仍在盘上
    fails2, _ = audit_baseline_index(bad)
    assert fails2, "反例测试失败：删掉 1 条索引后仍 PASS ⇒ 判据无区分力"
    print(f"✅ 反例测试通过：删 1 条索引 ⇒ 报 {len(fails2)} 条（{fails2[0][:48]}…）")
    return 0 if not fails else 1


def capture(browser, only: str = None) -> tuple[list[dict], list[str]]:
    """采集基线：全页面 1440 + E3 四态（组件级）+ 三视口。返回 (manifest 条目, 失败列表)。

    only: 场景名**前缀**过滤（同 test）——定向补采新场景用，不触碰其余既有基线；
    命中集之外的条目**原样保留**在 manifest 里（见函数末尾的合并写回）。
    """
    manifest: list[dict] = []
    failures: list[str] = []
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    # 交易日语义（R270 · 裁定 ④）：非交易日对这些场景**不采集**，不落假 FAIL
    trade_day, trade_day_detail = _trade_day_state()

    # 1) 全页面基线（整页 1440）
    page = _new_page(browser, 1440)
    try:
        for name, url, ready, th in FULL_PAGES:
            scenario = f"page-1440-{name}"
            if not _want(scenario, only):
                continue
            if scenario in TRADE_DAY_SCENARIOS and trade_day is False:
                print(f"⏭️ SKIP {scenario}: 非交易日（{trade_day_detail}）⇒ 不采集"
                      f"（旧基线原地留档，回归侧同样判 SKIP）")
                continue
            fname = f"page-1440-{name}.png"
            try:
                _goto(page, url, ready)
                page.screenshot(path=str(BASE_DIR / fname), full_page=True)
                manifest.append({"scenario": f"page-1440-{name}", "file": fname, "url": url,
                                 "viewport": 1440, "readySelector": ready, "delayMs": SETTLE_MS,
                                 "threshold": th, "type": "full-page"})
                print(f"✅ 全页面 {name}: 已采集基线")
            except Exception as e:  # noqa: BLE001
                failures.append(f"page-1440-{name}: {e}")
                print(f"❌ 全页面 {name}: {e}")
    finally:
        page.close()

    # 2) E3 四态（组件级聚焦 .e3-dashboard，拦截 line-progress）
    for state, data in E3_STATES.items():
        if not _want(f"e3-{state}", only):
            continue
        fname = f"e3-{state}.png"
        p = _new_page(browser, 1440)
        try:
            _install_e3_routes(p, data)
            _goto(p, "/?view=report", "← 大盘")
            loc = p.locator(".e3-dashboard")
            loc.wait_for(state="visible", timeout=45000)
            p.wait_for_timeout(500)  # 等 300ms 淡入动画完成
            loc.screenshot(path=str(BASE_DIR / fname))
            manifest.append({"scenario": f"e3-{state}", "file": fname, "url": "/?view=report",
                             "viewport": 1440, "readySelector": ".e3-dashboard", "delayMs": 500,
                             "threshold": 0.1, "type": "component", "mock": f"line-progress={state}"})
            print(f"✅ E3 四态 {state}: 已采集基线")
        except Exception as e:  # noqa: BLE001
            failures.append(f"e3-{state}: {e}")
            print(f"❌ E3 四态 {state}: {e}")
        finally:
            p.close()

    # 3) 三视口 home + report（整页）
    for vp in VIEWPORTS:
        ctx = browser.new_context(viewport={"width": vp, "height": 900})
        vp_page = ctx.new_page()
        vp_page.add_init_script(f"localStorage.setItem('stockpulse_token', '{E2E_TOKEN}')")
        try:
            for name, url, ready, th in VIEWPORT_PAGES:
                scenario = f"viewport-{vp}-{name}"
                if not _want(scenario, only):
                    continue
                if scenario in TRADE_DAY_SCENARIOS and trade_day is False:
                    print(f"⏭️ SKIP {scenario}: 非交易日（{trade_day_detail}）⇒ 不采集")
                    continue
                fname = f"viewport-{vp}-{name}.png"
                try:
                    _goto(vp_page, url, ready)
                    vp_page.screenshot(path=str(BASE_DIR / fname), full_page=True)
                    manifest.append({"scenario": f"viewport-{vp}-{name}", "file": fname, "url": url,
                                     "viewport": vp, "readySelector": ready, "delayMs": SETTLE_MS,
                                     "threshold": th, "type": "responsive"})
                    print(f"✅ 视口 {vp} {name}: 已采集基线")
                except Exception as e:  # noqa: BLE001
                    failures.append(f"viewport-{vp}-{name}: {e}")
                    print(f"❌ 视口 {vp} {name}: {e}")
        finally:
            vp_page.close()
            ctx.close()

    # 4) E6 场景（第一档 3 条 + 第二档甲案 2 条；readySelector / 动作 / 注入口径见上方常量注释）
    for name, url, vp, ready, th, click_sel in E6_SCENARIOS:
        if not _want(f"e6-{name}", only):
            continue
        fname = f"e6-{name}.png"
        p = _new_page(browser, vp)
        try:
            if name in E6_MOCKS:
                # 注入必须在 goto **之前**：页面一挂载就发请求，晚挂 route 会漏掉首个请求
                E6_MOCKS[name](p)
            _goto(p, url, ready, click_sel=click_sel)
            _screenshot(p, BASE_DIR / fname, E6_SHOT.get(name))
            item = {"scenario": f"e6-{name}", "file": fname, "url": url,
                    "viewport": vp, "readySelector": ready, "delayMs": SETTLE_MS,
                    "threshold": th, "type": "full-page"}
            if name in E6_MOCKS:
                item["mock"] = name  # 复采侧据此重装（与 E3 段 `"mock"` 字段同形）
            if name in E6_SHOT:
                item["shot"] = E6_SHOT[name]  # 超长图处置（限高截到指定容器）
            if click_sel:
                item["clickBeforeWait"] = click_sel  # 落地所需的最小动作能力（可复算）
            if name in E6_ASSERTS:
                # 采集侧也跑真判据：基线若建在「注入没生效」的图上，此后所有回归都在比一张错基线
                for label, ok, detail in E6_ASSERTS[name](browser, p):
                    print(f"   {'✅' if ok else '❌'} [断言] {label}: {detail}")
                    if not ok:
                        failures.append(f"e6-{name} 断言 {label}: {detail}")
            manifest.append(item)
            print(f"✅ E6 {name}: 已采集基线")
        except Exception as e:  # noqa: BLE001
            failures.append(f"e6-{name}: {e}")
            print(f"❌ E6 {name}: {e}")
        finally:
            p.close()

    # 冻结态标识盖章（第二段甲案）：一次性盖到本轮**每一条**上 ——
    # 采集侧写、回归侧核，双侧同源；不写这条会出现「冻了个新的、基线还是旧的」（详见 `_frozen_state`）
    fs = _frozen_state()
    for it in manifest:
        it["frozenState"] = fs

    # manifest **合并**写回：`--only` 定向采集时只更新命中条目，其余条目原样保留
    # （直接覆盖会把 manifest 截成只剩本轮命中项 —— 既有基线图还在盘上却失去索引）
    # ⚠ 本条注释此前是**唯一**的护栏 ⇒ R263 起升级为运行期断言（见 `audit_baseline_index`）
    merged: dict = {}
    if MANIFEST.exists():
        for it in json.loads(MANIFEST.read_text(encoding="utf-8")):
            merged[it["scenario"]] = it
    for it in manifest:
        merged[it["scenario"]] = it
    # `requiresTradeDay` 盖章（R270）：常量是唯一真源，采集侧写进 manifest ⇒ 回归侧据此判 SKIP
    for it in merged.values():
        if it["scenario"] in TRADE_DAY_SCENARIOS:
            it["requiresTradeDay"] = True
    MANIFEST.write_text(
        json.dumps(list(merged.values()), ensure_ascii=False, indent=2), encoding="utf-8")

    # 写后复核（`v1.8.17③` 回填实测 / `v1.8.15①` 写完整读）：索引面与盘面必须相等，否则本轮判失败
    audit_fails, eqline = audit_baseline_index(list(merged.values()))
    print(eqline)
    failures.extend(audit_fails)
    return manifest, failures


def _capture_for_test(browser, item: dict, out_dir: Path) -> tuple[str, list]:
    """按 manifest 条目重采集一张「当前」截图（E3 四态重新装 mock；全页面直接导航）。

    返回 `(文件名, 真判据断言行)` —— 后者只对甲案场景非空（见 `E6_ASSERTS`）。
    """
    fname = item["file"]
    asserts: list = []
    if item["type"] == "component":
        state = item["mock"].split("=")[-1]
        p = _new_page(browser, item["viewport"])
        try:
            _install_e3_routes(p, E3_STATES[state])
            _goto(p, item["url"], "← 大盘")
            p.locator(".e3-dashboard").wait_for(state="visible", timeout=45000)
            p.wait_for_timeout(500)
            p.locator(".e3-dashboard").screenshot(path=str(out_dir / fname))
        finally:
            p.close()
    else:
        p = _new_page(browser, item["viewport"])
        try:
            # 与采集侧同一张表：`item["mock"]` 命中即重装（甲案没有这一步 ⇒ 回归图是真实态、必然爆表）
            if item.get("mock") in E6_MOCKS:
                E6_MOCKS[item["mock"]](p)
            if _forced_trade_day() and _needs_trade_day(item):
                _install_forced_trade_day(p)  # 对照：页面侧 is_trade_day 也置 True
            _goto(p, item["url"], item["readySelector"],
                  click_sel=item.get("clickBeforeWait"))
            _screenshot(p, out_dir / fname, item.get("shot"))
            if item.get("mock") in E6_ASSERTS:
                asserts = E6_ASSERTS[item["mock"]](browser, p)
        finally:
            p.close()
    return fname, asserts


def test(browser, manifest: list[dict], only: str = None) -> list[str]:
    """回归比对：按 manifest 重采集当前图，与基线做 canvas 像素 diff，逐条判 mismatch ≤ 阈值。

    only: 场景名**前缀**过滤（如 `e6-`）——只跑命中条目，便于定向验收而不触碰既有基线。
    甲案场景（`item["mock"]` 命中 `E6_ASSERTS`）额外跑 DOM 真判据，PASS/FAIL 逐条打印。
    """
    failures: list[str] = []
    CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    cur_fs = _frozen_state()
    trade_day, trade_day_detail = _trade_day_state()
    rows = []
    n_pass = n_fail = n_skip = 0
    print(f"[交易日] {trade_day_detail} ⇒ "
          f"{'交易日' if trade_day else ('非交易日' if trade_day is False else '未知（不 SKIP，照常比对）')}")
    for item in manifest:
        if only and not item["scenario"].startswith(only):
            continue
        base_path = BASE_DIR / item["file"]
        if not base_path.exists():
            failures.append(f"{item['scenario']}: 基线缺失")
            n_fail += 1
            continue
        # 交易日语义（R270 · 裁定 ④ · 判据见 `_trade_day_state`）：非交易日 ⇒ **显式 SKIP**，
        # **不计 FAIL** —— 页面整段不挂载属「环境不满足」，与「页面真坏了」是两种读数，
        # 混在一起就是假失败污染回归信号（裁定 ④ 理由原文）
        if trade_day is False and _needs_trade_day(item):
            rows.append({"scenario": item["scenario"], "skipped": TRADE_DAY_SKIP_TAG,
                         "pass": None, "detail": trade_day_detail})
            n_skip += 1
            print(f"⏭️ SKIP {item['scenario']}: 声明 requiresTradeDay 且当日非交易日"
                  f"（{trade_day_detail}）⇒ 跳过像素比对，不计 FAIL")
            continue
        # 冻结态双侧核对（第二段甲案判据 3）：不符即报红，**不进像素比对**
        # —— 否则「冻了个新的、基线还是旧的」会伪装成「页面真的变了」
        if item.get("frozenState") != cur_fs:
            failures.append(f"{item['scenario']}: 冻结态不符（基线 {item.get('frozenState')} "
                            f"≠ 当前 {cur_fs}）⇒ 回归结果无意义")
            print(f"❌ {item['scenario']}: 冻结态不符（基线 {item.get('frozenState')} ≠ 当前 {cur_fs}）")
            n_fail += 1
            continue
        try:
            fname, asserts = _capture_for_test(browser, item, CURRENT_DIR)
            for label, ok, detail in asserts:
                print(f"   {'✅' if ok else '❌'} [断言] {label}: {detail}")
                if not ok:
                    failures.append(f"{item['scenario']} 断言 {label}: {detail}")
            diff = _pixel_diff(browser, base_path, CURRENT_DIR / fname)
            mismatch_pct = diff["mismatch"] * 100.0
            th = item["threshold"]
            ok = diff["sameDims"] and mismatch_pct <= th
            if not ok:
                failures.append(f"{item['scenario']}: mismatch {mismatch_pct:.3f}% > 阈值 {th}%")
            n_pass += 1 if ok else 0
            n_fail += 0 if ok else 1
            rows.append({"scenario": item["scenario"], "mismatchPct": round(mismatch_pct, 4),
                         "threshold": th, "sameDims": diff["sameDims"], "pass": bool(ok),
                         "skipped": None})
            print(f"{'✅' if ok else '❌'} {item['scenario']}: mismatch {mismatch_pct:.3f}% / 阈值 {th}%")
        except Exception as e:  # noqa: BLE001
            failures.append(f"{item['scenario']}: {e}")
            n_fail += 1
            print(f"❌ {item['scenario']}: {e}")
    # 统计（裁定 ④：SKIP 与 FAIL 必须是两种东西 —— 分开计数、分开落盘）
    print(f"\n统计：PASS {n_pass} / FAIL {n_fail} / SKIP {n_skip}"
          f"（SKIP 口径 = {TRADE_DAY_SKIP_TAG}，不计入 FAIL）")
    (OUT_DIR / "test_report.json").write_text(
        json.dumps({"tradeDay": trade_day, "tradeDayDetail": trade_day_detail,
                    "stats": {"pass": n_pass, "fail": n_fail, "skip": n_skip},
                    "rows": rows, "failures": failures}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return failures


def main() -> int:
    mode = "test" if "--mode" in sys.argv and "test" in sys.argv else "capture"
    # `--audit`：只跑「索引-盘面对账」（无 playwright、秒级，可挂定时/CI）；
    # `--audit --selftest`：附反例测试（v1.8.19①），供判据自证用
    if "--audit" in sys.argv:
        if "--selftest" in sys.argv:
            return _audit_selftest()
        fails, line = audit_baseline_index(
            json.loads(MANIFEST.read_text(encoding="utf-8")))
        print(line)
        for f in fails:
            print(f"  ❌ {f}")
        return 1 if fails else 0
    # `--frozen-drift`：冻结态「态不得漂」阴性判据 + 阳性对照（派单 `20260919-2326` · 2026-09-20 并入）。
    # 判据本体放独立脚本 `frozen_state_drift_check.py`：它必须起**两个独立进程**调后端
    # （排除 lru_cache / Session 级进程内缓存这类假阴性），且要读 2.6 GB 冻结母本
    # ⇒ 不塞进本脚本的像素回归路径，这里只做入口（与 `--audit` 同层，秒级/分钟级、可挂 CI）。
    if "--frozen-drift" in sys.argv:
        import subprocess
        # 开关**后面的参数一律透传**（`--negative-only` / `--date` / `--selftest`…）：
        # 不透传 = 用户以为传了、其实没生效 —— 正是本项目最忌的「静默失效」形状。
        _i = sys.argv.index("--frozen-drift")
        return subprocess.call([sys.executable,
                                str(Path(__file__).with_name("frozen_state_drift_check.py"))]
                               + sys.argv[_i + 1:])
    # --only <前缀>：只跑场景名前缀命中的条目（定向验收用，不触碰其余基线）
    only = None
    if "--only" in sys.argv:
        _i = sys.argv.index("--only")
        if _i + 1 < len(sys.argv):
            only = sys.argv[_i + 1]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            if mode == "capture":
                manifest, failures = capture(browser, only=only)
                print(f"\n采集完成：本轮 {len(manifest)} 张基线"
                      f"{f'（only={only}）' if only else ''} → {BASE_DIR}")
            else:
                manifest = json.loads((OUT_DIR / "manifest.json").read_text(encoding="utf-8"))
                failures = test(browser, manifest, only=only)
                n_hit = sum(1 for it in manifest
                            if not only or it["scenario"].startswith(only))
                print(f"\n比对完成：{n_hit} 场景（manifest 共 {len(manifest)} 条"
                      f"{f'，only={only}' if only else ''}）→ 结果 {OUT_DIR / 'test_report.json'}")
        finally:
            browser.close()

    if failures:
        print(f"\n共 {len(failures)} 条失败:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    # Windows 控制台默认 GBK，emoji（✅/❌）会抛 UnicodeEncodeError，重配为 UTF-8（smoke_test.py 同款）
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
