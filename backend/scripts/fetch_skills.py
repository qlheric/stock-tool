"""第五轮：席位百科 + seats JSON + seat_db 代码。"""
import os
import time
import urllib.request

OUT = r"G:/workagent1/stock-tool/skills-ref"
TARGETS = [
    ("uzi-seat-encyclopedia", "wbh604/UZI-Skill", "main", "skills/lhb-analyzer/references/seat-encyclopedia.md"),
    ("uzi-seats-2026-json", "wbh604/UZI-Skill", "main", "skills/lhb-analyzer/assets/seats-2026.json"),
    ("uzi-seat-db-py", "wbh604/UZI-Skill", "main", "skills/deep-analysis/scripts/lib/seat_db.py"),
]
MIRRORS = [
    "https://cdn.jsdelivr.net/gh/{repo}@{branch}/{path}",
    "https://fastly.jsdelivr.net/gh/{repo}@{branch}/{path}",
    "https://gcore.jsdelivr.net/gh/{repo}@{branch}/{path}",
]


def try_fetch(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


for name, repo, branch, path in TARGETS:
    dest = os.path.join(OUT, name + ".md" if name.endswith(("encyclopedia")) else name + (".json" if "json" in name else ".py"))
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print(f"[SKIP] {name}")
        continue
    got = False
    for m in MIRRORS:
        url = m.format(repo=repo, branch=branch, path=path)
        for attempt in range(2):
            try:
                data = try_fetch(url)
                if data and not data.startswith(b"<!DOCTYPE"):
                    with open(dest, "wb") as f:
                        f.write(data)
                    print(f"[OK] {name} ({len(data)}B) -> {dest}", flush=True)
                    got = True
                    break
            except Exception as exc:  # noqa: BLE001
                print(f"[retry] {name} {url.split('/')[2]} :: {type(exc).__name__}", flush=True)
                time.sleep(2)
        if got:
            break
        time.sleep(2)
    if not got:
        print(f"[FAIL] {name}", flush=True)
print("done")
