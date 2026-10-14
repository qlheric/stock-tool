# -*- coding: utf-8 -*-
"""验单 0306 验收③：徽章文本必须与**成本后**判定一致（status_net=fail 不得显示「达标」）。

背景：单 0306 三.1 + 验收 3——「达标判定只认成本后」；且 0306 教训「小字缺陷 VLM 看不见」
→ 视觉复核会漏，必须**抓 DOM 文本**逐行对账，不看截图。

做法：无头打开 ?view=e3，逐 `.e3-row` 抓「线名 / 徽章 / 成本后 E(R) / 成本前 E(R)」四元组，
      断言：er_net < 0 的行徽章不得为「达标」。

跑法：G:\\develop\\Python\\python.exe scripts\\claude_e3_badge_probe.py
"""
import asyncio
import json
import sys

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
sys.stdout.reconfigure(encoding="utf-8")

from app.core.config import settings  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402

TOKEN = getattr(settings, "access_token", "") or ""


async def main() -> int:
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1440, "height": 1700})
        await page.add_init_script(
            "try{localStorage.setItem('stockpulse_token', %s)}catch(e){}" % json.dumps(TOKEN)
        )
        await page.goto("http://127.0.0.1:8765/?view=e3", wait_until="networkidle", timeout=60000)
        await page.wait_for_timeout(3500)

        rows = await page.eval_on_selector_all(
            ".e3-row",
            """els => els.map(e => ({
                line: e.querySelector('.e3-label')?.textContent?.trim(),
                badge: e.querySelector('.e3-badge')?.textContent?.trim(),
                erNet: e.querySelector('.e3-meta')?.textContent?.match(/E\(R\)成本后\s*([+-]?[\d.]+)%/)?.[1],
                erGross: e.querySelector('.e3-meta')?.textContent?.match(/成本前\s*([+-]?[\d.]+)%/)?.[1],
                meta: e.querySelector('.e3-meta')?.textContent?.replace(/\s+/g, ' ').trim(),
            }))""",
        )
        print("徽章对账（行 / 徽章 / 成本后E(R) / 成本前E(R)）:")
        bad = []
        checked = 0
        for r in rows:
            print(f"  {r['line']}\t{r['badge']}\t{r['erNet']}\t{r['erGross']}")
            print(f"      meta全文: {r['meta']}")
            net = float(r["erNet"]) if r["erNet"] not in (None, "--") else None
            if net is None:
                continue
            checked += 1
            if net < 0 and r["badge"] == "达标":
                bad.append(r)
        assert checked > 0, "成本后 E(R) 一个都没抓到 —— 断言空转，探针失效"
        print(f"\n断言：成本后 E(R)<0 的行徽章不为「达标」（实检 {checked}/{len(rows)} 行） → {'PASS' if not bad else 'FAIL ' + str(bad)}")
        await browser.close()
        return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
