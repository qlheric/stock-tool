"""UI 2.0 P0 · 三宽度无头截图（1440/768/320）供 DSH 视觉复核。

复用 backstop.py 的截图模式（Python Playwright，不引 npm 依赖）：
- 隔离后端 8766（测试库）+ 前端 dev server（PROXY_TARGET=8766）已起后运行；
- 主页有 2s 实时轮询，networkidle 永不满足 → domcontentloaded + 等特征文本「市场情绪周期」；
- 鉴权：ACCESS_TOKEN=e2e-token → add_init_script 种 localStorage stockpulse_token；
- 视口截图（非 full_page）：展示各宽度下的真实首屏布局，高度 900 对齐 backstop.py。

用法：
  E2E_TOKEN=e2e-token BASE=http://localhost:5174 python frontend/e2e/ui20_p0_shot.py
输出：frontend/e2e/ui20-p0/home-{1440,768,320}.png
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("BASE", "http://localhost:5174")
E2E_TOKEN = os.environ.get("E2E_TOKEN", "e2e-token")
OUT_DIR = Path(__file__).resolve().parent / "ui20-p0"
VIEWPORTS = [1440, 768, 320]
SETTLE_MS = 1500  # 等实时行情/动画沉降（略放宽，覆盖数据加载）


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for vp in VIEWPORTS:
            ctx = browser.new_context(viewport={"width": vp, "height": 900})
            page = ctx.new_page()
            page.add_init_script(f"localStorage.setItem('stockpulse_token', '{E2E_TOKEN}')")
            fname = f"home-{vp}.png"
            try:
                page.goto(BASE + "/", wait_until="domcontentloaded", timeout=45000)
                page.wait_for_selector("text=市场情绪周期", timeout=45000)
                page.wait_for_timeout(SETTLE_MS)
                page.screenshot(path=str(OUT_DIR / fname))  # 视口截图
                print(f"✅ {vp}: 已截 {OUT_DIR / fname}")
            except Exception as e:  # noqa: BLE001
                failures.append(f"{vp}: {e}")
                print(f"❌ {vp}: {e}")
            finally:
                ctx.close()
        browser.close()

    if failures:
        print(f"\n共 {len(failures)} 条失败:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("三宽度截图完成 ✅")
    return 0


if __name__ == "__main__":
    # Windows 控制台默认 GBK，emoji 会抛 UnicodeEncodeError，重配 UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
