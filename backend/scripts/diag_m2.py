"""临时脚本：测试早盘宝深度精选。"""
from app.services.morning_service import run_morning_screen

r = run_morning_screen(limit=10)
print(f"早盘宝: 扫描{r['scanned']} 竞价入选{r['qualified']} 初选{r.get('preliminary_count')} 精选{len(r['results'])}")
print(f"建议分布: {r['suggestion_dist']}")
for x in r["results"][:6]:
    print(f"  [{x['suggestion']}] {x['name']} 精选分{x['refine_score']} 竞价分{x.get('bid_score')} 方向{x.get('direction')}")
    for reason in x.get("reasons", [])[:2]:
        print(f"      - {reason}")
