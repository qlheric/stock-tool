"""
前端关键路径 E2E 冒烟测试（Playwright，webapp-testing 技能）

覆盖 5 条关键路径：主页 / 早盘宝 / 尾盘宝 / 选股器 / 进化理想（E3 三线达标）

每条路径校验 4 点：
  1. 页面可打开（goto domcontentloaded + 等特征文本）
  2. 无控制台报错（console error + pageerror）
  3. 核心区域可见（页面特征文本存在）
  4. API 无 401/500（/api 请求响应状态码 < 400）

用法（前置：隔离后端 8766 + 前端 dev server 已起，BASE 指向 dev server）：
  E2E_TOKEN=e2e-token [BASE=http://localhost:5174] python frontend/e2e/smoke_test.py

进化理想说明：E3 三线达标仪表盘（E3Dashboard）嵌在复盘页 ?view=report 的
「🎯 三线达标进度」区块；复盘在收盘前 is_ready=false 会提前 return 不挂载该面板，
故该条路径 mock reports/daily 为就绪（仅绕过收盘门槛），evolution 三接口
（line-progress/dashboard/master）仍走真实后端校验无 401/500。

退出码：0 = 全通过，1 = 有失败
"""
import json
import os
import sys
from playwright.sync_api import sync_playwright

BASE = os.environ.get("BASE", "http://localhost:5174")
E2E_TOKEN = os.environ.get("E2E_TOKEN", "")

# (名称, URL, 核心区域特征文本, 是否 mock 今日复盘为就绪) —— 特征文本取自各页
# header/标题，避免与导航按钮歧义；仅进化理想路径需要 mock 复盘就绪（见 docstring）
CASES = [
    ("主页", "/", "市场情绪周期", False),
    ("早盘宝", "/?view=morning", "早盘宝", False),
    ("尾盘宝", "/?view=tail", "盘尾宝", False),
    ("选股器", "/?view=screener", "选股器", False),
    ("进化理想", "/?view=report", "三线达标进度", True),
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


def run() -> int:
    failures: list[str] = []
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

        for name, path, marker, mock_report in CASES:
            console_errors.clear()
            api_errors.clear()
            if mock_report:
                _mock_daily_ready(page)
            try:
                # 主页有 2s 实时轮询，networkidle 永不满足，故用 domcontentloaded + 等特征文本
                page.goto(BASE + path, wait_until="domcontentloaded", timeout=30000)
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
    # Windows 控制台默认 GBK，emoji（✅/❌）会抛 UnicodeEncodeError，重配为 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run())
