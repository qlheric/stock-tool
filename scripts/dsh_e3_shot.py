# -*- coding: utf-8 -*-
"""DSH 亲验：E3 三线达标仪表盘 v2 页面截图 + DOM 断言（无头 Chromium）。

用途：改完前端后**必须亲眼看**（截图交 Guide Dog 视觉复核），并断言关键 DOM 存在。
跑法：G:\\develop\\Python\\python.exe scripts\\dsh_e3_shot.py [url]
产出：logs/e3_dashboard_shot.png + stdout（DOM 计数 / 控制台错误 / 页面文本）
"""
import asyncio
import json
import pathlib
import sys

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
sys.stdout.reconfigure(encoding="utf-8")

from app.core.config import settings  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402

TOKEN = getattr(settings, "access_token", "") or ""
URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765/?view=e3"
_MODE = "home" if "--home" in sys.argv else ("click" if "--click" in sys.argv else "url")
OUT = pathlib.Path(r"G:\workagent1\stock-tool\logs") / f"e3_shot_{_MODE}.png"


async def main() -> int:
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1440, "height": 1700})
        errs: list[str] = []
        page.on("console", lambda m: errs.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
        # AuthGate 读 localStorage.stockpulse_token；无令牌会弹口令框 → 注入后再导航
        await page.add_init_script(
            "try{localStorage.setItem('stockpulse_token', %s)}catch(e){}" % json.dumps(TOKEN)
        )
        # ⚠️ 开盘后首页要拉实时数据（overview 实测 ~12s）→ 禁用 networkidle（永远等不到空闲，
        # 会把"页面慢"误报成"页面坏"）。统一 domcontentloaded + 显式等目标元素。
        # --click：从首页点导航按钮进入（老大真实路径），非 URL 直达；两者都要过
        if "--home" in sys.argv:
            # 首页首屏（三线达标横条必须在这里可见——老大打开首页就要看出差别）
            await page.goto("http://127.0.0.1:8765/", wait_until="domcontentloaded", timeout=90000)
            try:
                await page.get_by_text("三线达标进度").first.wait_for(timeout=60000)
            except Exception:  # noqa: BLE001
                print("warn: 未等到『三线达标进度』文本（接口慢或失败，继续取证）")
            await page.wait_for_timeout(2500)
        elif "--click" in sys.argv:
            await page.goto("http://127.0.0.1:8765/", wait_until="domcontentloaded", timeout=90000)
            btn = page.locator("button.nav-btn", has_text="三线达标").first
            print("nav button count:", await page.locator("button.nav-btn", has_text="三线达标").count())
            # 开盘后首页很慢（实测 overview ~12s）→ 必须等按钮**可见**再点，否则点了个还没渲染的节点
            await btn.wait_for(state="visible", timeout=60000)
            await btn.click()
            try:
                await page.locator(".e3-dashboard").first.wait_for(timeout=60000)
            except Exception:  # noqa: BLE001
                print("warn: 点击后未等到 .e3-dashboard")
            await page.wait_for_timeout(3000)
        else:
            await page.goto(URL, wait_until="domcontentloaded", timeout=90000)
            try:
                await page.locator(".e3-dashboard").first.wait_for(timeout=45000)
            except Exception:  # noqa: BLE001
                print("warn: 未等到 .e3-dashboard")
            await page.wait_for_timeout(2000)
        await page.wait_for_timeout(1000)

        counts = {}
        for sel in (".e3-dashboard", ".e3-row", ".e3-matrix-table", ".e3-env", ".e3-waterfall", ".e3-turnover"):
            counts[sel] = await page.locator(sel).count()
        # 关键数值文本（防"渲染出来了但数字是错的/双负号"这类只有抓文本才看得见的缺陷）
        labels = {}
        for sel in (".e3-wf-num", ".e3-to-kpi", ".e3-env-label", ".e3-env-band-text", ".e3-value", ".e3-cell"):
            labels[sel] = await page.locator(sel).all_inner_texts()
        # 首屏是否落在口令框（= token 没生效）
        gate = await page.locator(".auth-input").count()
        strip = await page.get_by_text("三线达标进度").count()   # 首页横条（--home 模式断言）
        text = (await page.inner_text("body"))[:1800]
        await page.screenshot(path=str(OUT), full_page=True)

        print("url:", page.url)
        print("DOM:", json.dumps(counts, ensure_ascii=False))
        print("TEXT:", json.dumps(labels, ensure_ascii=False))
        print("auth-gate:", gate)
        print("home-strip(三线达标进度):", strip)
        print("console errors:", json.dumps(errs[:12], ensure_ascii=False))
        print("shot:", OUT, OUT.stat().st_size if OUT.exists() else "MISSING")
        print("---- page text ----")
        print(text)
        await browser.close()
    # 判定：--home 看首屏横条；其余看 E3 仪表盘本身；两者都不允许出现口令框
    if gate:
        return 1
    return 0 if (strip > 0 if _MODE == "home" else counts[".e3-dashboard"] > 0) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
