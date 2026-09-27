# -*- coding: utf-8 -*-
"""回放评估读数**只读接口**（`/api/v1/evolution/replay-eval`）单测 · 派单 `20260926-2240`。

覆盖三件事（每条都带**能红的对照**，不是只写绿屏）：
  ① 空态纪律 —— 无件 / 指定 date 无件 / 件坏，三种都不是「省略字段」也不是「把 None 写成 0」；
  ② 只读纪律 —— 调用前后目录逐件快照不变（证不写盘、不触发重算）；
  ③ 取件口径 —— 取「**文件名里的日期最大**」那件，**不是 mtime 最新**那件
     （阴性对照：把旧日期的件 mtime 改成最新，若实现按 mtime 取就会拿到错件 ⇒ 断言能红）。
"""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import replay_eval as re_mod

client = TestClient(app)

ENVELOPE_KEYS = {
    "status", "status_note", "read_only", "recompute_triggered", "reading_path",
    "reading_generated_at", "reading_file_mtime", "data_as_of", "latest_available_date",
    "reading",
}


def _sample_reading(end: str, n: int, *, win_rate=None) -> dict:
    """造一份最小合格读数（形状照 `logs/replay_eval/` 的真实产物裁剪，只留被测字段）。"""
    return {
        "generated_at": "%sT21:48:09+08:00" % end,
        "module": "app.services.replay_eval",
        "purpose": "回放样本 → 样本外评估读数",
        "window": {"start": "2026-03-22", "end": end, "days": 180, "test_ratio": 0.3},
        "criteria_version": "v2",
        "lines": {
            "short": {"line": "short", "n_test_total": 0, "aggregate": None},
            "mid": {"line": "mid", "n_test_total": n, "aggregate": {"n": n, "win_rate": win_rate}},
            "long": {"line": "long", "n_test_total": 0, "aggregate": None},
        },
        "all_passed": False,
        "verdict": "未达标",
    }


def _write(out_dir: Path, end: str, n: int, **kw) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / ("replay_eval_%s.json" % end)
    p.write_text(json.dumps(_sample_reading(end, n, **kw), ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return p


def _snapshot(out_dir: Path) -> dict:
    if not out_dir.is_dir():
        return {}
    return {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(out_dir.glob("*.json"))}


class TestPickByFileNameNotMtime:
    """③ 取件口径（**本文件唯一带区分力的判据** —— 实现换成按 mtime 取即变红）。"""

    def test_latest_is_by_date_not_mtime(self, tmp_path):
        _write(tmp_path, "2026-09-01", n=10)
        newest = _write(tmp_path, "2026-09-17", n=20)
        # 阴性对照：把**旧日期**那件的 mtime 顶到最新（模拟被 touch / 同步）
        os.utime(tmp_path / "replay_eval_2026-09-01.json", (2_000_000_000, 2_000_000_000))

        got = re_mod.read_reading(out_dir=tmp_path)

        assert got["latest_available_date"] == "2026-09-17"
        assert got["data_as_of"] == "2026-09-17"
        assert Path(got["reading_path"]).name == newest.name


class TestEmptyStates:
    """① 空态纪律：不许省略字段、不许把 None 变 0。"""

    def test_no_file(self, tmp_path):
        got = re_mod.read_reading(out_dir=tmp_path / "not_exist")
        assert got["status"] == re_mod.STATUS_NO_READING
        assert set(got) == ENVELOPE_KEYS          # 键恒齐
        assert got["reading"] is None             # 不编空骨架
        assert got["data_as_of"] is None          # 不编日期

    def test_date_missing_does_not_fall_back(self, tmp_path):
        _write(tmp_path, "2026-09-17", n=20)
        got = re_mod.read_reading(date="2026-09-18", out_dir=tmp_path)
        assert got["status"] == re_mod.STATUS_NO_READING
        assert got["reading"] is None             # **不回落**到 09-17
        assert got["latest_available_date"] == "2026-09-17"   # 但把可用日期如实告知

    def test_broken_json(self, tmp_path):
        tmp_path.mkdir(parents=True, exist_ok=True)
        (tmp_path / "replay_eval_2026-09-17.json").write_text("{ 坏件", encoding="utf-8")
        got = re_mod.read_reading(out_dir=tmp_path)
        assert got["status"] == re_mod.STATUS_UNREADABLE
        assert got["reading"] is None
        assert set(got) == ENVELOPE_KEYS

    def test_insufficient_keeps_none(self, tmp_path):
        """全部线 n=0 ⇒ `insufficient`，且 `None` 仍是 `None`（**不写成 0**）。"""
        _write(tmp_path, "2026-09-17", n=0, win_rate=None)
        got = re_mod.read_reading(out_dir=tmp_path)
        assert got["status"] == re_mod.STATUS_INSUFFICIENT
        assert got["reading"]["lines"]["short"]["aggregate"] is None
        assert got["reading"]["lines"]["mid"]["aggregate"]["win_rate"] is None
        # 阳性同框：同一条线 n>0 时必须判 ok（证 status 不是恒 insufficient）
        _write(tmp_path, "2026-09-18", n=7, win_rate=55.0)
        assert re_mod.read_reading(date="2026-09-18", out_dir=tmp_path)["status"] == re_mod.STATUS_OK


class TestReadOnly:
    """② 只读纪律：调用不改盘上任何字节。"""

    def test_no_write_no_recompute(self, tmp_path):
        p = _write(tmp_path, "2026-09-17", n=20)
        before = _snapshot(tmp_path)
        got = re_mod.read_reading(out_dir=tmp_path)
        assert _snapshot(tmp_path) == before, "只读接口改动了盘上文件"
        assert got["read_only"] is True
        assert got["recompute_triggered"] is False

        # 阳性对照：同一目录快照在**写盘**后必须发生变化（证快照判据不是恒真）
        _write(tmp_path, "2026-09-18", n=1)
        assert _snapshot(tmp_path) != before
        assert p.exists()


class TestRoute:
    """路由层（真实 URL，非直调函数）。"""

    def test_route_ok(self, tmp_path, monkeypatch):
        from app.services import replay_eval as m

        _write(tmp_path, "2026-09-17", n=42, win_rate=57.7)
        monkeypatch.setattr(m, "DEFAULT_OUT_DIR", tmp_path)   # 只换落点，不动真实 logs
        r = client.get("/api/v1/evolution/replay-eval")
        assert r.status_code == 200
        body = r.json()
        assert body["code"] == 0
        assert body["data"]["status"] == "ok"
        assert body["data"]["reading"]["lines"]["mid"]["aggregate"]["win_rate"] == 57.7

    def test_route_empty(self, monkeypatch):
        from app.services import replay_eval as m

        monkeypatch.setattr(m, "DEFAULT_OUT_DIR", Path("G:/__no_such_dir_r461__"))
        r = client.get("/api/v1/evolution/replay-eval")
        assert r.json()["data"]["status"] == "no_reading"
        assert r.json()["data"]["reading"] is None
