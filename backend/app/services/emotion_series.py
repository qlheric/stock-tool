"""757 交易日「真相情绪序列」只读加载器（旁挂纳管 · 2026-09-29）。

定位（旁挂，不接管）
--------------------
本模块是**只读旁路**：战报 / 复盘 / 进化**可以**引用「真相序列」，但它
**不接管任何现有读取路径** —— 现有链路继续读 `emotion_daily` 表；
是否切换由老大拍板，切换前本模块只提供查询能力，落地即用、不改任何调用方。

唯一数据源（不重算、不复制）
---------------------------
    G:\\workagent1\\stock-tool\\data\\emotion_rebuilt\\emotion_series_rebuilt.csv
    758 行（含表头）＝ **757 交易日**，15 列，2023-08-15 ~ 2026-09-28
同目录 `manifest.json`（口径）与 `README.md`（复现命令）。
**严禁**把该 CSV 复制成第二份，也**不重算**序列（重建脚本 `rebuild_series.py` 与产物同目录）。
⚠️ 2026-09-29 实测：`G:\\workagent1\\_dsh_tmp\\emotion_series_rebuilt\\emotion_series_rebuilt.csv`
   与上面这一份 **SHA256 相同**（前序任务的副本）⇒ 存在「两份同名同内容文件」，
   **本模块只认上面 `SERIES_PATH` 这一个路径**；若要清理副本请由老大拍板（本模块不删文件）。

口径要点（照抄 manifest.json，供后人）
-------------------------------------
* `amount_total` 单位＝**元**；原始 `vol` 单位＝**手**
  （佐证列 `amount_unit_probe = amount_total / sum(vol*close*100) ≈ 1`）。
* `pct_chg` 单位＝**百分数**（9.8 即 +9.8%）。
* `adj_factor` **恒 1.0**（全表唯一值，列未填充）⇒ 序列为**不复权**口径；
  ⇒ **不要**用序列里的绝对价格做阈值/因子（前复权价会随未来除权整体重缩放）。
* **指数行已排除**：`amount IS NULL` 的四行指数
  （`000016.SH` / `000300.SH` / `000852.SH` / `000905.SH`，共 208 行）。
* **涨停给双口径**：`limit_up_count`＝口径A（`pct_chg >= 9.8`，不分板块档位）；
  `limit_up_count_exact`＝口径B（`close` ＝精确涨停价，**＝生产 emotion_service 口径**，
  与库内 `emotion_daily.limit_up_count` 同一口径，是唯一可对表的涨停列）。
* `true_limit_up`＝口径B 中剔除 `ST/*ST/S*ST` 名称前缀。
* `max_height`＝最长「往前连续命中精确涨停价」天数；`max_height_ts`＝其对应个股（无则空）。
* `activity`＝**涨占比 × 100**（`up_count/(up+down+flat)×100`），**不是量能**；
  与库内 `emotion_daily.activity`（akshare legu 口径）**不可混用**。
  ⚠️ 该列**不在 CSV 里**（15 列无 activity），本模块也**不代算**。
* ⚠️ 已知缺失：2023-08-15 全市场 `pct_chg` 为 NULL（取数窗口首行派生字段必空）
  ⇒ 序列第 1 日 `up/down/flat = 0`；近期每日 2~3 行（停牌/复牌股）缺 `pct_chg`。
* ⚠️ 该 CSV 为 **UTF-8 带 BOM** ⇒ 一律用 `utf-8-sig` 读（否则首列名会被 BOM 污染，
  见 `columns()` docstring）。

接口约定
--------
* `SERIES_PATH`  —— 唯一数据源 CSV 的常量路径。
* `columns()`    —— 返回 CSV 表头列名（顺序一致），用于与 CSV 对表。
* `load(start=None, end=None)` —— 返回 **list[dict]**（不是 pandas）：每个 dict ＝ 一个交易日，
  键顺序＝CSV 表头顺序，按 `trade_date` **升序**；`start`/`end` 为**闭区间** ISO 日期
  （`"YYYY-MM-DD"`，也接受 `date`/`datetime`），空串/None 表示不限。空单元格 → `None`，
  `_INT_COLUMNS` 转 `int`，`_FLOAT_COLUMNS` 转 `float`，其余保持 `str`。
* `latest(date=None)` —— 取某日一行（`date=None` ⇒ 序列最后一日）；该日不在序列中返回 `None`。
* `compare_with_db(date)` —— **只读**返回「重建值 vs `emotion_daily` 库值」的差异字典
  （供战报/复盘引用）：`fields` 逐列给 `rebuilt / db / diff / match / caliber`，
  并以 `same_caliber_ok / identical / summary` 给出**同口径**判定结论。

只读保证
--------
* 本模块**零写库调用**：不含任何落库/改库入口（保存情绪、SQL 增删改、ORM 批量写、
  建表/改表、事务提交 —— 一律不存在）。
  ⇒ 静态自证：对上述「落库类符号」grep 本文件，**期望 0 命中**；
  ⚠️ 正因如此，本文件**刻意不写出那些符号的字面量**（连注释里也不写），
  否则自证会被自己的注释打红。可复跑命令见交付说明 / `_dsh_tmp` 下的自证脚本。
* 读 CSV 用标准库 `csv`，只读打开。
* 读库一律 **`mode=ro` URI ＋ `PRAGMA query_only=1`**（连上后**回读该 pragma 断言 == 1**，
  不满足即抛错），因此即使代码被误改也无法落库。
"""
from __future__ import annotations

import csv
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

__all__ = [
    "SERIES_PATH",
    "MANIFEST_PATH",
    "DB_PATH_FALLBACK",
    "EXPECTED_COLUMNS",
    "INT_COLUMNS",
    "FLOAT_COLUMNS",
    "columns",
    "load",
    "latest",
    "compare_with_db",
    "resolve_db_path",
]

# ── 路径常量 ────────────────────────────────────────────────────────────────
# 唯一数据源：不改、不复制、不重算。
SERIES_PATH = Path(
    r"G:\workagent1\stock-tool\data\emotion_rebuilt\emotion_series_rebuilt.csv"
)
MANIFEST_PATH = SERIES_PATH.parent / "manifest.json"
# 库路径回退（仅当配置不可得时使用）：stock-tool/data/stock_tool.db
DB_PATH_FALLBACK = SERIES_PATH.parent.parent / "stock_tool.db"

# ── 列口径常量（与 CSV 表头逐字一致，供对表自证）────────────────────────────
EXPECTED_COLUMNS: tuple[str, ...] = (
    "trade_date",
    "limit_up_count",
    "limit_up_count_exact",
    "limit_down_count",
    "true_limit_up",
    "up_count",
    "down_count",
    "flat_count",
    "max_height",
    "max_height_ts",
    "amount_total",
    "amount_unit_probe",
    "stock_rows",
    "pct_chg_missing_rows",
    "adj_factor",
)

INT_COLUMNS: tuple[str, ...] = (
    "limit_up_count",
    "limit_up_count_exact",
    "limit_down_count",
    "true_limit_up",
    "up_count",
    "down_count",
    "flat_count",
    "max_height",
    "stock_rows",
    "pct_chg_missing_rows",
)
FLOAT_COLUMNS: tuple[str, ...] = (
    "amount_total",
    "amount_unit_probe",
    "adj_factor",
)

# ── 与 emotion_daily 对表的口径分组 ─────────────────────────────────────────
# 同口径可比（参与 identical 判定）：库列 -> (重建列, 口径说明)
SAME_CALIBER: dict[str, tuple[str, str]] = {
    "limit_up_count": (
        "limit_up_count_exact",
        "同口径=口径B 精确涨停价（生产 emotion_service 口径）",
    ),
    "limit_down_count": (
        "limit_down_count",
        "同口径=精确跌停价（库该列历史多数日取自 legu，故历史日常不一致）",
    ),
    "true_limit_up": ("true_limit_up", "同口径=口径B 剔除 ST/*ST"),
    "max_height": ("max_height", "同口径=精确涨停价连续高度"),
}
# 口径不同（只报差异、不参与 identical 判定）：库列 -> 说明
DIFF_CALIBER: dict[str, str] = {
    "limit_up_count_A": (
        "重建 limit_up_count＝口径A(pct_chg>=9.8 不分板块档位)，"
        "库 limit_up_count＝口径B；两者恒不等，仅在 fields 内并列展示"
    ),
    "up_count": "重建=K线 pct_chg>0 家数；库=akshare legu『上涨』家数（股票池不同）",
    "down_count": "重建=K线 pct_chg<0 家数；库=akshare legu『下跌』家数（股票池不同）",
    "activity": "库=legu 市场活跃度；重建序列无此列（涨占比可由 up/down/flat 现算，口径不同，不代算）",
    "flat_count": "重建有、库无对应列（pct_chg==0 家数）",
}


# ── CSV 只读读取 ────────────────────────────────────────────────────────────
def columns() -> list[str]:
    """返回唯一数据源 CSV 的表头列名（顺序一致）。

    ⚠️ 该 CSV 是 **UTF-8 带 BOM**（首 3 字节 `EF BB BF`，2026-09-29 亲验），
    必须用 `utf-8-sig` 打开，否则首列名会变成 `'\\ufefftrade_date'`
    ⇒ `load()` 的行里**取不到** `trade_date` 键、`latest(date)` 恒返回 None。
    """
    with SERIES_PATH.open("r", encoding="utf-8-sig", newline="") as fh:
        return next(csv.reader(fh))


def _coerce(raw: dict[str, str]) -> dict[str, Any]:
    """把一行原始字符串按列口径转型；空单元格 -> None。"""
    row: dict[str, Any] = {}
    for key, value in raw.items():
        text = (value or "").strip()
        if text == "":
            row[key] = None
        elif key in INT_COLUMNS:
            row[key] = int(float(text))
        elif key in FLOAT_COLUMNS:
            row[key] = float(text)
        else:
            row[key] = text
    return row


def _iter_rows() -> Iterator[dict[str, Any]]:
    # utf-8-sig：该 CSV 带 BOM（见 columns() 的说明），不剥 BOM 会毁掉首列名
    with SERIES_PATH.open("r", encoding="utf-8-sig", newline="") as fh:
        for raw in csv.DictReader(fh):
            yield _coerce(raw)


def _norm_date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:10] if text else None


def load(start: Any = None, end: Any = None) -> list[dict[str, Any]]:
    """读序列，返回按 `trade_date` 升序的 **list[dict]**（每元素＝一个交易日）。

    `start`/`end` 为**闭区间** ISO 日期（`"YYYY-MM-DD"`，也接受 date/datetime）；
    None 或空串表示该端不限。纯读：只打开 CSV，不写任何文件、不触库。
    """
    lo = _norm_date(start)
    hi = _norm_date(end)
    rows = []
    for row in _iter_rows():
        day = row.get("trade_date")
        if lo and day is not None and day < lo:
            continue
        if hi and day is not None and day > hi:
            continue
        rows.append(row)
    rows.sort(key=lambda r: r.get("trade_date") or "")
    return rows


def latest(date: Any = None) -> dict[str, Any] | None:
    """取某日一行；`date=None` ⇒ 序列最后一日。该日不在序列中返回 None。"""
    target = _norm_date(date)
    if target is None:
        rows = load()
        return rows[-1] if rows else None
    for row in _iter_rows():
        if row.get("trade_date") == target:
            return row
    return None


# ── 库侧只读读取 ────────────────────────────────────────────────────────────
def resolve_db_path() -> Path:
    """解析生产库路径：`DATABASE_URL` 环境变量 > `app.core.config.settings` > 默认回退。

    只读配置（不建引擎、不连库）；配置不可得时回退到 `stock-tool/data/stock_tool.db`。
    """
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        try:  # 仅读配置对象；不 import app.core.database，避免建可写引擎
            from app.core.config import settings  # noqa: PLC0415

            url = (settings.database_url or "").strip()
        except Exception:  # noqa: BLE001 - 配置不可得即回退，不吞业务错误
            url = ""
    for prefix in ("sqlite:///", "sqlite://"):
        if url.startswith(prefix):
            raw = url[len(prefix) :]
            if raw:
                return Path(raw)
    return DB_PATH_FALLBACK


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    """以 `mode=ro` + `PRAGMA query_only=1` 打开库，并回读断言只读态。"""
    uri = db_path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        con.execute("PRAGMA query_only=1")
        got = con.execute("PRAGMA query_only").fetchone()
        if not got or int(got[0]) != 1:
            raise RuntimeError(f"只读断言失败：PRAGMA query_only={got!r}")
    except Exception:
        con.close()
        raise
    return con


def _read_db_row(db_path: Path, date: str) -> dict[str, Any] | None:
    con = _connect_ro(db_path)
    try:
        cur = con.execute(
            "SELECT trade_date, limit_up_count, limit_down_count, true_limit_up,"
            " max_height, up_count, down_count, activity, emotion_score, emotion_phase"
            " FROM emotion_daily WHERE trade_date = ?",
            (date,),
        )
        hit = cur.fetchone()
        if hit is None:
            return None
        keys = (
            "trade_date",
            "limit_up_count",
            "limit_down_count",
            "true_limit_up",
            "max_height",
            "up_count",
            "down_count",
            "activity",
            "emotion_score",
            "emotion_phase",
        )
        return dict(zip(keys, hit))
    finally:
        con.close()


def compare_with_db(date: Any) -> dict[str, Any]:
    """**只读**比对「重建序列 vs `emotion_daily` 库值」，返回差异字典。

    判定口径（重要）：
    * `fields` 逐列给 `rebuilt / db / diff / match / caliber`；
    * `identical` **只在 `SAME_CALIBER`（同口径）字段上判定** —— `up_count`/`down_count`
      是「K线涨跌家数 vs akshare legu 涨跌家数」两种股票池，`limit_up_count` 口径A/B 恒不等，
      故它们只并列展示、不改判结论；
    * `summary` 形如「重建（涨停35/跌停60）与库（涨停35/跌停60）一致」，供战报直接引用。
    """
    target = _norm_date(date)
    rebuilt = latest(target)
    db_path = resolve_db_path()
    db_row = None
    db_error = None
    if target:
        try:
            db_row = _read_db_row(db_path, target)
        except Exception as exc:  # noqa: BLE001 - 只读读取失败要如实回报
            db_error = f"{type(exc).__name__}: {exc}"

    result: dict[str, Any] = {
        "trade_date": target,
        "series_path": str(SERIES_PATH),
        "db_path": str(db_path),
        "db_read_mode": "sqlite URI mode=ro + PRAGMA query_only=1（连上后回读断言）",
        "found_in_series": rebuilt is not None,
        "found_in_db": db_row is not None,
        "db_error": db_error,
        "fields": {},
        "same_caliber_ok": None,
        "identical": None,
        "summary": "",
        "notes": [],
    }

    if rebuilt is None:
        result["summary"] = f"重建序列中没有 {target}（不判一致）"
        return result
    if db_row is None:
        result["summary"] = (
            f"库中无 {target} 记录（重建：涨停{rebuilt.get('limit_up_count_exact')}"
            f"/跌停{rebuilt.get('limit_down_count')}；不判一致）"
        )
        return result

    fields: dict[str, Any] = {}
    mismatches: list[str] = []
    for db_col, (rebuilt_col, caliber) in SAME_CALIBER.items():
        rv = rebuilt.get(rebuilt_col)
        dv = db_row.get(db_col)
        diff = None if (rv is None or dv is None) else rv - dv
        match = (rv is not None and dv is not None and rv == dv)
        fields[db_col] = {
            "rebuilt": rv,
            "rebuilt_column": rebuilt_col,
            "db": dv,
            "diff": diff,
            "match": match,
            "caliber": caliber,
            "participates": True,
        }
        if not match:
            mismatches.append(f"{db_col}(重建 {rv} vs 库 {dv})")

    # 口径A：只并列展示（恒不等于库口径B）
    rv_a = rebuilt.get("limit_up_count")
    dv_lu = db_row.get("limit_up_count")
    fields["limit_up_count_A"] = {
        "rebuilt": rv_a,
        "rebuilt_column": "limit_up_count",
        "db": dv_lu,
        "diff": None if (rv_a is None or dv_lu is None) else rv_a - dv_lu,
        "match": (rv_a is not None and dv_lu is not None and rv_a == dv_lu),
        "caliber": DIFF_CALIBER["limit_up_count_A"],
        "participates": False,
    }
    for db_col in ("up_count", "down_count"):
        rv = rebuilt.get(db_col)
        dv = db_row.get(db_col)
        fields[db_col] = {
            "rebuilt": rv,
            "rebuilt_column": db_col,
            "db": dv,
            "diff": None if (rv is None or dv is None) else rv - dv,
            "match": (rv is not None and dv is not None and rv == dv),
            "caliber": DIFF_CALIBER[db_col],
            "participates": False,
        }
    if rebuilt.get("flat_count") is not None:
        fields["flat_count"] = {
            "rebuilt": rebuilt.get("flat_count"),
            "rebuilt_column": "flat_count",
            "db": None,
            "diff": None,
            "match": None,
            "caliber": DIFF_CALIBER["flat_count"],
            "participates": False,
        }
    if db_row.get("activity") is not None:
        fields["activity"] = {
            "rebuilt": None,
            "rebuilt_column": None,
            "db": db_row.get("activity"),
            "diff": None,
            "match": None,
            "caliber": DIFF_CALIBER["activity"],
            "participates": False,
        }

    r_lu = rebuilt.get("limit_up_count_exact")
    r_ld = rebuilt.get("limit_down_count")
    d_lu = db_row.get("limit_up_count")
    d_ld = db_row.get("limit_down_count")
    ok = not mismatches
    if ok:
        result["summary"] = (
            f"重建（涨停{r_lu}/跌停{r_ld}）与库（涨停{d_lu}/跌停{d_ld}）一致"
        )
    else:
        result["summary"] = (
            f"重建（涨停{r_lu}/跌停{r_ld}）与库（涨停{d_lu}/跌停{d_ld}）**不一致**："
            + "；".join(mismatches)
        )

    result["fields"] = fields
    result["same_caliber_ok"] = ok
    result["identical"] = ok
    result["same_caliber_mismatches"] = mismatches
    result["db_emotion_score"] = db_row.get("emotion_score")
    result["db_emotion_phase"] = db_row.get("emotion_phase")
    result["notes"] = [
        "库内 emotion_score / emotion_phase 属库侧字段（重建序列不含），此处仅抄录、不判定。",
        DIFF_CALIBER["up_count"],
        DIFF_CALIBER["activity"],
        "库读全程 mode=ro + PRAGMA query_only=1，本函数不写任何库/文件。",
    ]
    return result


if __name__ == "__main__":  # 手工查看：python -X utf8 -m app.services.emotion_series
    rows = load()
    print(f"series rows={len(rows)} columns={len(columns())}")
    print(f"range={rows[0]['trade_date']} ~ {rows[-1]['trade_date']}")
    print(f"latest={latest()}")
    print(compare_with_db("2026-09-28")["summary"])
