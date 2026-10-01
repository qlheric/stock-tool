"""板块码桥「上次完整映射落盘兜底」（派单 `20261001-0755` §三）。

立据（09-30 实况）：桥源（push2delay clist）**间歇 502** —— 同一进程 07:40 还
`504/504 BK` 达标、07:44 就 `0/350` 不完整 ⇒ 387 个同花顺板块全解不出 ⇒ 当日 0 行。
本测试要证四件事（同 `test_concept_coverage_alarm.py` 的「能红 / 不乱红 / 边界会回退」族）：
1. **正常路径**：桥完整 ⇒ 落盘（字节数>0、含 savedAt/count/md5），且**这次没用缓存**；
2. **抖动路径**：桥打空 ⇒ 用缓存兜底（`bridge_cache_used=True`）、能解出 BK 行、告警带「用缓存」；
3. **边界阴性**（兜底不是永动机）：缓存改名 / 超 TTL / md5 改坏 ⇒ **必须回落**（0 行 + 告警）；
4. **语义不混**：兜底时 `bridge_complete` 仍为 False（它答的是「**本次**桥是否完整」）。

隔离：`_BOARD_MAP_CACHE` 一律改到 tmp_path（生产 `data/cache/` 只读不写）；`_notify_agent` 拦空。
"""
import datetime as dt
import hashlib
import json

import pytest

import app.services.concept_adapter as ca
from app.services.concept_service import resolve_boards_to_bk

# 硬阈值 350 ⇒ ≥350 条才判「完整」（复用生产常量，别另抄一个数字）
N_FULL = 504


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    """① 缓存落点改到 tmp；② 拦推送；③ 复位进程内基线（免得抬高别的测试的合格线）。"""
    import app.collectors.jobs as jobs

    monkeypatch.setattr(jobs, "_notify_agent", lambda title, content: None)
    monkeypatch.setattr(ca, "_BOARD_MAP_CACHE", tmp_path / "cache" / "em_board_code_map.json")
    monkeypatch.setattr(ca, "_bridge_last_good", 0)
    return tmp_path / "cache" / "em_board_code_map.json"


def _boards(n: int, source_code="BK") -> list[dict]:
    """造 n 个板块行；`source_code="BK"` = 东财码（列表自带），`"T"` = 同花顺合成码（要走桥）。"""
    out = []
    for i in range(n):
        code = ("BK%04d" % i) if source_code == "BK" else ("T%08x" % i)
        out.append({"concept_code": code, "concept_name": "板块%d" % i, "pct_chg": 0.0,
                    "lead_stock": "", "up_down": "", "total_mv": None, "source": "ths"})
    return out


def _ok_fetch(n: int = N_FULL):
    return lambda: ca.BoardsFetch(_boards(n), n, [], 6)


def _empty_fetch():
    """抖动：第 1/2/3 页全 502 ⇒ 重试后仍失败 ⇒ 0 条（09-30 实况）。"""
    return lambda: ca.BoardsFetch([], 0, [1, 2, 3], 0)


def _seed_cache(path, n: int = N_FULL, saved_ago_h: float = 0.0, md5_broken: bool = False):
    """按生产落盘格式造一份缓存（含 md5 校验），供兜底路径读。"""
    mp = {"板块%d" % i: "BK%04d" % i for i in range(n)}
    canon = json.dumps(mp, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    saved = dt.datetime.now() - dt.timedelta(hours=saved_ago_h)
    payload = {
        "savedAt": saved.isoformat(timespec="seconds"),
        "count": n,
        "md5": ("0" * 32) if md5_broken else hashlib.md5(canon.encode("utf-8")).hexdigest(),
        "map": mp,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


# ---------- 甲 正常路径：桥完整 ⇒ 落盘 ----------

def test_complete_bridge_persists_cache(monkeypatch):
    monkeypatch.setattr(ca, "_fetch_boards_em", _ok_fetch())
    m = ca.fetch_em_board_code_map()

    assert m.bridge_complete is True, "504 条（≥350）必须判完整"
    assert m.bridge_cache_used is False, "本次真取全 ⇒ **不许**标成用了缓存"

    path = ca._BOARD_MAP_CACHE
    assert path.exists(), "达标却未落盘"
    assert path.stat().st_size > 0, "缓存文件字节数必须 > 0"
    blob = json.loads(path.read_text(encoding="utf-8"))
    assert blob["count"] == N_FULL
    assert blob["savedAt"] and blob["md5"], "必须带 savedAt + md5"
    assert dt.datetime.fromisoformat(blob["savedAt"]), "savedAt 必须是合法 ISO 时间"
    # md5 必须真在校验内容（改一个字节就该对不上）—— 否则「校验」是摆设
    canon = json.dumps(blob["map"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert blob["md5"] == hashlib.md5(canon.encode("utf-8")).hexdigest()


# ---------- 乙 抖动路径：桥打空 ⇒ 用缓存兜底，且写出 BK 行 ----------

def test_jitter_falls_back_to_cache_and_writes_bk(monkeypatch, caplog):
    # 先在「桥好」的时候把缓存备上（正常路径落盘）
    monkeypatch.setattr(ca, "_fetch_boards_em", _ok_fetch())
    ca.fetch_em_board_code_map()

    # 桥抖了：第 1/2/3 页全 502
    monkeypatch.setattr(ca, "_fetch_boards_em", _empty_fetch())
    with caplog.at_level("ERROR"):
        m = ca.fetch_em_board_code_map()

    # ① 语义不混：本次桥**确实**不完整
    assert m.bridge_complete is False, "兜底不得把『本次桥不完整』粉饰成完整"
    # ② 缓存事实另挂：用了哪一份、多少人
    assert m.bridge_cache_used is True, "空桥未走缓存兜底"
    assert m.bridge_cache_count == N_FULL
    assert dt.datetime.fromisoformat(m.bridge_cache_saved_at)
    # ③ 兜底出来的映射可用于解析（=「写出 BK 行」的依据）
    assert len(m) > 0, "兜底后映射仍为空 ⇒ 当日照旧 0 行"
    assert all(ca.is_em_bk_code(v) for v in m.values()), "缓存里混进非 BK 码"
    # ④ 告警必须带出缓存（DSH §三.2 明写）
    errs = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert errs, "桥不完整必须 ERROR"
    assert any("用缓存" in t for t in errs), "告警文案没带出缓存信息：%s" % errs

    # ⑤ 端到端：同花顺 T 码板块经这份兜底映射**解析成 BK 行**（绝不落 T 码）
    resolved, diag = resolve_boards_to_bk(_boards(5, source_code="T"), em_map=m)
    assert diag["resolved"] == 5 and diag["unresolved"] == 0
    assert all(b["concept_code"].startswith("BK") for b in resolved)


# ---------- 丙 边界阴性：兜底有上限，不是永远兜 ----------

def _jitter_after_seed(monkeypatch, mutate):
    """种子缓存 → 按 mutate 破坏 → 空桥跑一次，返回 (映射, caplog 文本)。"""
    monkeypatch.setattr(ca, "_fetch_boards_em", _ok_fetch())
    ca.fetch_em_board_code_map()
    mutate(ca._BOARD_MAP_CACHE)
    monkeypatch.setattr(ca, "_fetch_boards_em", _empty_fetch())
    return ca.fetch_em_board_code_map()


def test_cache_missing_renamed_must_fall_back(monkeypatch, caplog):
    """缓存文件改名（不存在）⇒ **必须回落** 0 行 + 告警。"""
    with caplog.at_level("ERROR"):
        m = _jitter_after_seed(
            monkeypatch, lambda p: p.rename(p.with_suffix(".moved")))
    assert m.bridge_cache_used is False, "缓存缺失却仍兜底 = 兜底没有边界"
    assert len(m) == 0, "缓存缺失时必须维持现状（当日 0 行）"
    assert m.bridge_complete is False
    texts = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert any("无可用缓存兜底" in t for t in texts), texts


def test_cache_over_ttl_must_fall_back(monkeypatch, caplog):
    """缓存超 TTL（默认 72h；这里造 73h 前）⇒ **必须回落**。"""
    assert ca.EM_BOARD_MAP_TTL_HOURS == 72.0, "TTL 默认值被改了（另：须可用 EM_BOARD_MAP_TTL_HOURS 覆盖）"
    with caplog.at_level("WARNING"):
        m = _jitter_after_seed(
            monkeypatch, lambda p: _seed_cache(p, saved_ago_h=73.0))
    assert m.bridge_cache_used is False
    assert len(m) == 0
    assert any("过期" in r.getMessage() for r in caplog.records if r.levelname == "WARNING")


def test_cache_broken_md5_must_fall_back(monkeypatch, caplog):
    """md5 对不上（文件被改坏）⇒ **必须回落**。"""
    with caplog.at_level("WARNING"):
        m = _jitter_after_seed(
            monkeypatch, lambda p: _seed_cache(p, md5_broken=True))
    assert m.bridge_cache_used is False
    assert len(m) == 0
    assert any("md5 校验失败" in r.getMessage() for r in caplog.records if r.levelname == "WARNING")


def test_cache_stale_by_one_hour_still_usable(monkeypatch):
    """对照（证明上两条红的是 TTL 而不是别的东西）：71h 前的缓存 **仍可兜底**。"""
    monkeypatch.setattr(ca, "_fetch_boards_em", _ok_fetch())
    ca.fetch_em_board_code_map()
    _seed_cache(ca._BOARD_MAP_CACHE, saved_ago_h=71.0)
    monkeypatch.setattr(ca, "_fetch_boards_em", _empty_fetch())
    m = ca.fetch_em_board_code_map()
    assert m.bridge_cache_used is True and len(m) == N_FULL


def test_persist_failure_does_not_break_fetch(monkeypatch, caplog):
    """落盘失败**不得**影响取数返回值（派单 §三.1 硬要求）。"""
    monkeypatch.setattr(ca, "_fetch_boards_em", _ok_fetch())
    # 让落盘不可写：把缓存路径指到一个「父路径是文件」的位置 ⇒ mkdir 必抛
    blocked = ca._BOARD_MAP_CACHE.parent
    blocked.parent.mkdir(parents=True, exist_ok=True)
    blocked.write_text("我是文件，不是目录", encoding="utf-8")
    with caplog.at_level("WARNING"):
        m = ca.fetch_em_board_code_map()
    assert m.bridge_complete is True and len(m) == N_FULL, "落盘失败把取数结果也带崩了"
    assert any("缓存落盘失败" in r.getMessage() for r in caplog.records)
