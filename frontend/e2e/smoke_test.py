"""
前端关键路径 E2E 冒烟测试（Playwright，webapp-testing 技能）

覆盖 6 条关键路径：L0 主屏（beta3 新入口，iframe 判据面）/ 老首页 / 早盘宝 / 尾盘宝 /
选股器 / 进化理想（E3 三线达标）

每条路径校验 4 点：
  1. 页面可打开（goto domcontentloaded + 等特征文本）
  2. 无控制台报错（console error + pageerror）
  3. 核心区域可见（页面特征文本存在）
  4. API 无 401/500（/api 请求响应状态码 < 400）

用法（前置：隔离后端 8766 + 前端 dev server 已起，BASE 指向 dev server；
       dev server 须以 `PROXY_TARGET=http://localhost:8766` 启动，否则 /api 会代理到 8765 生产后端）：
  E2E_TOKEN=e2e-token [BASE=http://localhost:5175] python frontend/e2e/smoke_test.py

隐性前置（不设会整轮归零，见下方 _ensure_browsers_path）：
  PLAYWRIGHT_BROWSERS_PATH —— 未设时脚本自动兜底为 G:\\Hermes\\.ms-playwright

进化理想说明：E3 三线达标仪表盘（E3Dashboard）嵌在复盘页 ?view=report 的
「🎯 三线达标进度」区块；复盘在收盘前 is_ready=false 会提前 return 不挂载该面板，
故该条路径 mock reports/daily 为就绪（仅绕过收盘门槛），evolution 三接口
（line-progress/dashboard/master）仍走真实后端校验无 401/500。

非交易日：主页「市场情绪周期」等当日行情区按设计不渲染（MarketOverview.tsx 的 nonTrading
门控），跑出来的失败是假红 ⇒ 本脚本先问后端 is_trade_day（权威日历，含节假日，**不按
周几硬判**），非交易日直接输出 `SKIP(非交易日)` 并退出 0（**不记 FAIL**）；考核按「首个
交易日」计。探测失败时按交易日照常跑 —— 不把真问题掩盖成 SKIP。`force=1` 可强制跑。

退出码：0 = 全通过（含 SKIP），1 = 有失败
"""
import json
import os
import sys
import urllib.request

# Windows 控制台默认 GBK，emoji（✅/❌）会抛 UnicodeEncodeError，重配为 UTF-8。
# 必须放在**任何输出之前**（含下方浏览器路径兜底那行日志）—— 否则重定向到文件时该行按 GBK 落盘，
# 与后续 UTF-8 输出混编码，读文件必乱码。
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Playwright 浏览器路径兜底（必须在 import playwright 之前）：
# 该 env 未被当前 shell 继承时，chromium.launch() 会去 %LOCALAPPDATA%\ms-playwright 找，
# 报 "Executable doesn't exist at ...chromium_headless_shell-1234\..." —— **报错指向的路径不是真因，
# 真因是环境变量未继承**，且后果是整轮 E2E 静默全灭（memory 坑 #73）。此处仅在未设时兜底。
_BROWSERS_PATH_FALLBACK = r"G:\Hermes\.ms-playwright"
if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH") and os.path.isdir(_BROWSERS_PATH_FALLBACK):
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = _BROWSERS_PATH_FALLBACK
    # 本行在 __main__ 的 stdout reconfigure 之前执行，故不用 emoji（Windows 控制台 GBK 会抛 UnicodeEncodeError）
    print(f"[smoke] PLAYWRIGHT_BROWSERS_PATH 未设置，已兜底为 {_BROWSERS_PATH_FALLBACK}")

from playwright.sync_api import sync_playwright  # noqa: E402 —— 必须在上面设完浏览器路径后再 import

BASE = os.environ.get("BASE", "http://localhost:5175")
E2E_TOKEN = os.environ.get("E2E_TOKEN", "")

# (名称, URL, 核心区域特征文本, 是否 mock 今日复盘为就绪, 判据面) —— 特征文本取自各页
# header/标题，避免与导航按钮歧义；仅进化理想路径需要 mock 复盘就绪（见 docstring）
# 判据面 face：'page' = 主文档（老页面）；'iframe' = 红客观察视图的原型帧 ——
#   原型内容是 iframe 文档，Playwright 的 page.wait_for_selector **不穿透 iframe**，
#   必须走 frame_locator，否则永远等不到（假红）。
CASES = [
    # 2026-09-20 beta3（派单 20260920-2103）：默认入口换成红客观察视图 L0 主屏 ⇒
    # 原「主页」一条拆成两条：L0 判新入口、"?view=market" 判老首页照旧可达
    # （老代码里 market **没有独立分支**、一直靠三元链末尾 fallback 到达，故须显式写全）
    ("L0 主屏", "/", "REDCON", False, "iframe"),
    # 老首页的判据文本用 footer 而**不是**「市场情绪周期」：后者按 is_trade_day 门控，
    # 非交易日不渲染 ⇒ force=1 强跑时必假红（本脚本默认 SKIP 正是为此）。
    # footer「本工具仅供学习研究」只随 market 视图渲染，恒在 ⇒ 既能证明老首页可达、又不受日历影响。
    ("老首页(经典视图)", "/?view=market", "本工具仅供学习研究", False, "page"),
    ("早盘宝", "/?view=morning", "早盘宝", False, "page"),
    ("尾盘宝", "/?view=tail", "盘尾宝", False, "page"),
    ("选股器", "/?view=screener", "选股器", False, "page"),
    ("进化理想", "/?view=report", "三线达标进度", True, "page"),
]

# 最小可用「就绪」复盘（backstop.py 同款 _MIN_REPORT）：ReportPage 据此越过收盘门槛
# 渲染 E3 面板；market/signals 等留空，ReportPage 均已判空容错。
_MIN_READY_REPORT = {
    "date": "2026-09-10",
    "generated_at": "2026-09-10T15:30:00",
    "is_ready": True,
    "market": None,
    "signals": [],
    "watch": [],
    "strategy_stats": [],
    "forecast": None,
}


def _mock_daily_ready(page) -> None:
    """mock 复盘接口返回就绪（仅进化理想路径用，绕过收盘前 is_ready=false 门槛）。"""
    page.route(
        "**/api/v1/reports/daily",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"code": 0, "msg": "ok", "data": _MIN_READY_REPORT}, ensure_ascii=False),
        ),
    )


def _trade_day_state() -> tuple[bool | None, str]:
    """问后端今天是否交易日（用后端权威日历，含节假日 —— 不按周几硬判）。

    返回 (是否交易日, 说明)。判定不了返回 (None, 原因)：调用方须按「照常跑」处理 ——
    宁可跑出真失败，也不因探测本身出错而误 SKIP（防把真问题掩盖成 SKIP）。
    """
    try:
        req = urllib.request.Request(BASE + "/api/v1/market/overview")
        if E2E_TOKEN:
            req.add_header("Authorization", f"Bearer {E2E_TOKEN}")
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = (json.loads(resp.read().decode("utf-8")).get("data") or {})
        flag = data.get("is_trade_day")
        if flag is None:
            return None, "overview 响应未含 is_trade_day"
        return bool(flag), f"后端 is_trade_day={flag}"
    except Exception as exc:  # noqa: BLE001
        return None, f"交易日探测失败: {exc}"


def run() -> int:
    failures: list[str] = []
    # 非交易日：主页「市场情绪周期」等当日行情区按设计不渲染（MarketOverview.tsx
    # nonTrading 门控），跑出来的失败是假红 ⇒ 输出 SKIP 不记 FAIL（考核按首个交易日计）
    trade_day, why = _trade_day_state()
    if trade_day is False:
        print(f"SKIP(非交易日): {why} —— 当日行情区按设计不渲染，本次不判定。")
        print("（考核按首个交易日计；加 force=1 可强制跑）")
        if os.environ.get("force") != "1":
            return 0
        print("⚠️ force=1 已设，忽略 SKIP 强制执行。")
    elif trade_day is None:
        print(f"⚠️ 交易日探测未成功（{why}），按交易日处理照常执行。")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        console_errors: list[str] = []
        api_errors: list[tuple[str, int]] = []
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(str(e)))
        page.on(
            "response",
            lambda r: api_errors.append((r.url, r.status))
            if "/api" in r.url and r.status >= 400
            else None,
        )
        # 鉴权：后端 access_token 非空时（pydantic-settings 空串=未设置陷阱，无法用
        # 空 env 关鉴权），用 add_init_script 在每次导航前种 token——比"先加载再注入"
        # 干净（后者会留下异步迟到的 401 响应污染计数）。
        if E2E_TOKEN:
            page.add_init_script(
                f"localStorage.setItem('stockpulse_token', '{E2E_TOKEN}')"
            )

        for name, path, marker, mock_report, face in CASES:
            console_errors.clear()
            api_errors.clear()
            if mock_report:
                _mock_daily_ready(page)
            try:
                # 主页有 2s 实时轮询，networkidle 永不满足，故用 domcontentloaded + 等特征文本
                page.goto(BASE + path, wait_until="domcontentloaded", timeout=30000)
                if face == "iframe":
                    # 原型内容在 iframe 内（见 CASES 上方的 face 说明）
                    page.frame_locator("iframe").locator(f"text={marker}").wait_for(timeout=20000)
                else:
                    page.wait_for_selector(f"text={marker}", timeout=20000)
                if console_errors:
                    failures.append(f"{name}: 控制台报错 {console_errors[:3]}")
                if api_errors:
                    failures.append(f"{name}: API 报错 {api_errors[:5]}")
                else:
                    print(f"✅ {name}: 打开正常，核心区域可见，无控制台/API 报错")
            except Exception as e:  # noqa: BLE001
                failures.append(f"{name}: {e}")
                print(f"❌ {name}: {e}")
            finally:
                if mock_report:
                    page.unroute("**/api/v1/reports/daily")

        browser.close()

    print()
    if failures:
        print(f"共 {len(failures)} 条失败:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print(f"{len(CASES)} 条关键路径全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(run())
