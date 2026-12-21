"""东财概念板块数据适配器（push2 clist 直连，2026-08-26 新增）。

为何自实现直连：项目原有概念数据走 akshare（同花顺 concept_daily）；但 akshare 的
东财概念接口（stock_board_concept_name_em/_cons_em）在当前环境实测失败
（RemoteDisconnected），而 push2.eastmoney.com 的 clist 直连稳定可用
（概念列表 total=504、成分股均返回）。故本 adapter 用 requests 直连东财 clist。

提供：
- fetch_concept_boards()   东财概念板块列表（BK码/名称/涨幅/领涨/涨跌家数）
- fetch_concept_members(bk_code)   某概念板块成分股（代码/名称/涨幅）

沿用项目 15s 超时全局 patch（app/collectors/_timeout_patch.py）+ 节流防封。
"""
import datetime as dt
import hashlib
import json
import os
import time
from typing import NamedTuple

import requests

from app.collectors.base import retry
from app.core.config import DATA_DIR
from app.core.logging import get_logger

logger = get_logger("concept_adapter", "data")

# 东财 push2delay clist 接口（延迟行情服，免费弱风控；主域 push2 当前IP被断开——2026-08-26实测）
_CLIST_URL = "https://push2delay.eastmoney.com/api/qt/clist/get"
# 概念板块过滤：m:90 + t:3
_CONCEPT_FS = "m:90+t:3+f:!50"

# 字段（f 码）：f12 代码 / f14 名称 / f2 最新价 / f3 涨跌幅 / f128 领涨股名 / f136 涨跌家数比 / f152 板块总市值
_BOARD_FIELDS = "f12,f14,f2,f3,f128,f136,f152"

# ── 跨源桥（板块码桥）完整性判据 —— 2026-09-29 落刀：改「自证」 ──────────────────
# 🔴 旧判据是**死代码**（结构上不可能报）：`if total and len(boards) < total`（`fetch_em_board_code_map` 尾），
#    而 `total` 取自**首响应自身**的 `data.total` —— 让被截断的那一次响应自己报"应有条数"，两边同源。
#    09-29 现场（logs/data-20260929.log）：15:00:02 `pn=1` 成功 100 条、`pn=2` 即 RemoteDisconnected，
#    桥只剩涨幅前 100；该行日志是改动前的旧格式（**未打 total**）⇒ 当日首响应 total 值**无法从日志直证**。
#    但两种取值下旧判据都报不出：total=100（首响应自身也被截断）⇒ `100 < 100` 恒假；
#    total=0（15:30 起源全断，当日 9 行 `首响应 total=0`）⇒ `if total` 短路。
#    ⇒ commit 082f6e0 那版修复无效，本单必须换成不依赖"嫌疑人口供"的判据。
# 自证口径：条数只与 ①**上次完整成功条数**（进程内基线）②**硬阈值** 比 —— 都是外部已知期望。
BRIDGE_MIN_COMPLETE = 350     # 硬阈值：概念板块历史 386–504（em 时代每次 504）⇒ <350 判截断
BRIDGE_MIN_RATIO = 0.9        # 与上次完整成功条数的比值线（不足 90% 判截断）
BRIDGE_PAGE_SIZE = 100        # 东财 clist 单页条数（pz=100）
BRIDGE_MAX_PAGE_FAILS = 3     # 单页重试仍失败 ⇒ 记录并续页；累计失败到此数即终止分页（complete=False）
BRIDGE_MAX_PAGES = 12         # 分页安全上限（504 条需 6 页；防 total 误报导致死循环）

# 「上次**完整**成功的桥条数」基线（**进程内**记忆）。重启后退回硬阈值兜底（日志注明用的是哪种判据）。
# 🔴 只由**完整**成功更新，且只增不减：截断值一旦成为基线，就会重演 09-24 那个老坑
#    （175 成了基线 ⇒ 判据永不再响 —— 基线越低，越不可能报警）。
_bridge_last_good = 0

# ── 桥缓存兜底（2026-10-01 派单 `20261001-0755`）─────────────────────────────
# 为何要落盘：桥的取数源（push2delay.eastmoney.com clist）**间歇 502** ——
# 09-28～09-30 多次「07:40 还 504/504、07:44 就 0」，桥一空 ⇒ 387 个同花顺板块
# 全解不出 BK 码 ⇒ 按「绝不落 T 码」纪律当日 0 行。把**上次完整映射**落盘，
# 本次桥抖时拿它兜底，把「整天 0 行」压回可用；抖过后桥自己会再抬高基线。
EM_BOARD_MAP_TTL_HOURS = float(os.environ.get("EM_BOARD_MAP_TTL_HOURS") or 72)
# 缓存落点：`data/cache/em_board_code_map.json`（`STOCKTOOL_DATA_DIR` 隔离时随之走）
_BOARD_MAP_CACHE = DATA_DIR / "cache" / "em_board_code_map.json"


def bridge_baseline() -> int:
    """当前「上次完整成功条数」基线（0 = 本进程尚无基线 ⇒ 判据只用硬阈值）。"""
    return _bridge_last_good


def bridge_min_required() -> tuple[int, str]:
    """自证判据的**合格线** ＋ 判据说明（纯函数：便于「造输入断言 / 改坏判据断言必须红」双向对照）。

    合格线 = `max(硬阈值 350, ceil(上次完整成功 × 0.9))`；不足即判「桥不完整」。
    无基线（首次运行 / 重启后）⇒ 只用硬阈值，返回值里注明用的是哪种判据。
    """
    base = _bridge_last_good
    if base <= 0:
        return BRIDGE_MIN_COMPLETE, "硬阈值 %d（本进程无上次成功基线）" % BRIDGE_MIN_COMPLETE
    # ceil(base × 0.9) 走整数运算：0.9×504 = 453.5999… 的浮点边界会把 454 误判成不足
    ratio_need = (base * 9 + 9) // 10
    if ratio_need > BRIDGE_MIN_COMPLETE:
        return ratio_need, ("上次完整成功 %d × %.1f = %d（高于硬阈值 %d，取它）"
                            % (base, BRIDGE_MIN_RATIO, ratio_need, BRIDGE_MIN_COMPLETE))
    return BRIDGE_MIN_COMPLETE, ("硬阈值 %d（上次完整成功 %d × %.1f = %d，未超过硬阈值）"
                                 % (BRIDGE_MIN_COMPLETE, base, BRIDGE_MIN_RATIO, ratio_need))


class BoardCodeMap(dict):
    """`板块名 → 东财 BK 码` 桥映射：**dict 契约逐字节不变**（`.get()`/`len()`/迭代照旧），
    只把完整性读数**挂成属性**（`bridge_complete` / `bridge_count` / `bridge_total` /
    `bridge_criterion` / `bridge_failed_pages`）。

    为何不改返回值形状（如返回 `(map, status)`）：`fetch_em_board_code_map` 的既有调用方与
    测试都**按 dict 用**（`concept_service.update_concept_members`、`tests/test_concept_coverage_alarm.py`
    的 monkeypatch 都是 `lambda: {...}`）⇒ 改形状即破坏既有契约。挂属性满足「只加字段、不改既有字段」。
    未走真桥（被替换 / 取数异常早退）时属性取保守缺省：`bridge_complete=False`。
    """

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.bridge_complete: bool = False
        self.bridge_count: int = len(self)
        self.bridge_total: int = 0
        self.bridge_criterion: str = ""
        self.bridge_failed_pages: list[int] = []
        # 缓存兜底读数（**只挂属性、不改 dict 形状**，同上面那条契约）。
        # 🔴 为何与 `bridge_complete` 分开：后者是「**本次**桥是否完整」的事实，
        #    兜底时**必须**保持 False —— 混成一个字段，消费面就分不清
        #    「这次真取全」和「拿旧快照凑的」，日后重演「静默错数」。
        self.bridge_cache_used: bool = False
        self.bridge_cache_saved_at: str = ""
        self.bridge_cache_count: int = 0


def _board_map_md5(mapping: dict) -> str:
    """映射的校验和：**排序键 ＋ 紧凑分隔符**再 md5 ⇒ 同一份映射无论何时落盘/读回都同值
    （不排序的话，dict 迭代序一变，校验就假红）。"""
    canon = json.dumps(mapping, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.md5(canon.encode("utf-8")).hexdigest()


def _persist_board_code_map(mapping: dict) -> None:
    """把**完整**桥映射落盘（`{savedAt, count, md5, map}`）。

    🔴 失败只 `WARNING`：落盘是**旁路**，磁盘满/只读都不能反过来影响本次取数返回值
    （派单 §三.1 明写）。故这里整段兜住异常、不抛出。
    """
    try:
        _BOARD_MAP_CACHE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "savedAt": dt.datetime.now().isoformat(timespec="seconds"),
            "count": len(mapping),
            "md5": _board_map_md5(mapping),
            "map": dict(mapping),
        }
        _BOARD_MAP_CACHE.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        logger.info("东财板块码桥缓存已落盘: %s（%d 条）", _BOARD_MAP_CACHE, len(mapping))
    except Exception as exc:  # noqa: BLE001  旁路失败不得影响取数
        logger.warning("板块码桥缓存落盘失败（不影响本次取数）: %s", exc)


def _load_board_code_map() -> dict | None:
    """读盘上最近一次完整映射。**文件缺失 / 结构不合法 / md5 对不上 / 超 TTL** ⇒ `None`（放弃兜底）。

    上限为何必须有（派单 §三.2）：缓存是**旧快照**；无上限兜底 = 拿过期映射写出
    「看着有、其实板块早改名/下架」的 BK 行 —— 比 0 行**更坏**（静默错数）。
    故过 `EM_BOARD_MAP_TTL_HOURS`（默认 72h，可用环境变量覆盖）即弃，回落当日 0 行。
    """
    try:
        raw = json.loads(_BOARD_MAP_CACHE.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001  缺失/坏 JSON 一律不兜底
        logger.warning("板块码桥缓存不可用（读取失败 ⇒ 放弃兜底，当日按 0 行处理）: %s", exc)
        return None
    if not isinstance(raw, dict):
        logger.warning("板块码桥缓存不可用（结构非对象 ⇒ 放弃兜底）")
        return None
    mp = raw.get("map")
    if not isinstance(mp, dict) or not mp:
        logger.warning("板块码桥缓存不可用（map 缺失/空 ⇒ 放弃兜底）")
        return None
    if raw.get("md5") != _board_map_md5(mp):
        logger.warning("板块码桥缓存不可用（md5 校验失败 ⇒ 放弃兜底）")
        return None
    try:
        saved = dt.datetime.fromisoformat(str(raw.get("savedAt") or ""))
    except ValueError:
        logger.warning("板块码桥缓存不可用（savedAt 不合法 ⇒ 放弃兜底）")
        return None
    age_h = (dt.datetime.now() - saved).total_seconds() / 3600.0
    if age_h > EM_BOARD_MAP_TTL_HOURS:
        logger.warning("板块码桥缓存过期（%.1fh > %.0fh ⇒ 放弃兜底，当日按 0 行处理）",
                       age_h, EM_BOARD_MAP_TTL_HOURS)
        return None
    # 形状守卫：缓存里非 `BK\d+` 的项一律丢掉（缓存由完整桥写入、本应都是 BK，
    # 防御的是**被手工改坏的文件** —— 底线仍是「绝不落 T 码」）。
    clean = {str(k): str(v) for k, v in mp.items() if is_em_bk_code(v)}
    if not clean:
        logger.warning("板块码桥缓存不可用（无合法 BK 项 ⇒ 放弃兜底）")
        return None
    return {"map": clean, "savedAt": saved.isoformat(timespec="seconds"), "count": len(clean)}


def _use_cache_fallback(out: BoardCodeMap) -> str:
    """本次桥不完整/为空 ⇒ 用盘上缓存兜底；返回**告警用**说明（没兜成 ⇒ 空串）。

    🔴 语义不得混：`bridge_complete` 仍表示「**本次**桥是否完整」（保持 False），
    缓存事实只挂到 `bridge_cache_*` 三个新属性上 ⇒ 消费面能分清「这次真取全」与「拿旧快照凑的」。
    已有本次解析结果以**本次为准**（`setdefault` 只补缺）—— 缓存不该覆盖真桥给的码。
    """
    cached = _load_board_code_map()
    if not cached:
        return ""
    for name, bk in cached["map"].items():
        out.setdefault(name, bk)
    out.bridge_cache_used = True
    out.bridge_cache_saved_at = cached["savedAt"]
    out.bridge_cache_count = cached["count"]
    saved_show = cached["savedAt"].replace("T", " ")[:16]
    return "用缓存(%s，%d 条)兜底，已补足桥映射至 %d 条" % (saved_show, cached["count"], len(out))


class BoardsFetch(NamedTuple):
    """`_fetch_boards_em` 的取数结果（分页诊断随行，供桥判据自证）。"""

    boards: list[dict]
    total: int              # 首响应 `data.total`：**仅作分页驱动/诊断**，判据不用它
    failed_pages: list[int]  # 重试后仍失败的页号（非空 ⇒ 桥必判不完整）
    pages: int              # 成功页数


class EmClistTransportError(ConnectionError):
    """东财 clist **连接层**失败（连接被断 / 超时 / HTTP 错）—— 传输类：该重试、该计入该源熔断。

    与 `SourceFormatError`（解析/接口改版 —— 重试无意义）相对：本异常的成因是"源不可达"，
    正是 `@retry` ＋ 按源熔断（`app/collectors/base.py`）为之设计的场景。

    🔴 **不得**让本异常逃出 `_fetch_boards_em`（板块列表链是 `fetch_concept_boards` 的兜底源：
    第一页失败若抛出，会把已成功的同花顺/新浪行情一起压掉、`concept_board` 当日 0 行 ——
    见 2026-09-29 派单的反例警告）。2026-09-29 落刀后板块分页**逐页**用它（`_fetch_boards_page`
    靠抛异常才走得到 `@retry`），但 `_fetch_boards_em` **逐页兜住**：记录该页并续页，
    绝不向上抛。所以「抛」与「不逃出」两件事并存，别把这里读成"板块链永不抛"。
    """


def _em_get(url: str, strict: bool = False) -> dict | None:
    """东财封装请求（带 UA/Referer），失败返回 None。

    `strict=False`（默认）：失败**返回 `None`** ⇒ 调用方自行收尾。
    `strict=True`：失败**抛** `EmClistTransportError` ⇒ 调用方的 `@retry(max_tries=3)`
    与按源熔断才真正生效。两条链都用它：成员链 = `fetch_concept_members`（2026-09-29 修），
    板块列表链 = `_fetch_boards_page`（2026-09-29 落刀：分页改「重试 ＋ 续页」）。
    （2026-09-29 事故：异常被吞成 `None` ⇒ 首败 `break` 返 `[]` 不抛 ⇒ 重试/熔断**从未生效**。）
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": "https://quote.eastmoney.com/",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        return json.loads(resp.text)
    except Exception as exc:  # noqa: BLE001
        logger.warning("东财 clist 请求失败 %s: %s", url[:80], exc)
        if strict:
            # 保留原始异常类型名（如 RemoteDisconnected）⇒ 告警文案能直接写出"源不可达"的证据
            raise EmClistTransportError("%s: %s" % (type(exc).__name__, exc)) from exc
        return None


def _f(value) -> float | None:
    try:
        if value is None or str(value).strip() in ("", "-", "--", "nan", "None"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value) -> int | None:
    v = _f(value)
    return int(v) if v is not None else None


@retry(max_tries=3)
def _ths_code(name: str) -> str:
    """同花顺该接口不给板块代码 ⇒ 用「T + 名称 md5 前 8 位」做**源内稳定码**（9 字符，可复算）。"""
    return "T" + hashlib.md5(name.encode("utf-8")).hexdigest()[:8]


def is_em_bk_code(code) -> bool:
    """东财板块码形状 = `BK` + 数字（实测 `BK0816` / `BK1051`）。

    2026-09-25 实测（派单 `20260925-2300` §一.1）：把同花顺/新浪的合成码当东财码用，
    `fs=b:T810bb79e+f:!50` 返回的是 **`total=None, rows=0`** —— **不是报错、是空集**。
    ⇒ 码空间不一致的症状是「静默 0 命中」，任何靠异常来发现的判据都抓不到它。
    """
    s = str(code or "")
    return s[:2] == "BK" and s[2:].isdigit()


def _alarm_bridge_incomplete(shape: str, count: int, total: int, failed_pages: list[int],
                             criterion: str, extra: str = "") -> None:
    """桥不完整 ⇒ `ERROR` ＋ `_notify_agent`（推送面可见）。

    🔴 2026-09-29 落刀（第二版）**必须接推送**：第一版刻意"只落日志、不推送"，
    理由是"桥截断不致当日停摆"——但它的**后果**与成分股链停摆等价（板块名解析不到 BK 码 ⇒
    当日不可采），而推送面完全看不到 ⇒ 09-29 那次截断只能靠人事后翻日志发现。
    推送标题带**形态关键词**：去重键 = 日期 + 标题 + 内容哈希，形态变了标题也变 ⇒ 不会被压成一条。
    """
    # 分母：首响应 total 拿不到（第 1 页就失败）时退回硬阈值并在文案里写明，避免造一个假分母
    denom = total or BRIDGE_MIN_COMPLETE
    denom_note = "" if total else "（首响应 total 缺失，分母取硬阈值）"
    msg = ("桥不完整 %d/%d(自证)：东财 clist 分页未取全 ⇒ 跨源桥窗口被截断，"
           "超出该窗口的板块名解析不到 BK 码、当日不可采%s；判据=%s；失败页=%s"
           % (count, denom, denom_note, criterion, failed_pages or "无"))
    if extra:
        msg = "%s；%s" % (msg, extra)
    logger.error("🔴 板块码桥不完整[%s]: %s", shape, msg)
    # 2026-10-16 降级（老大拍板）：东财 push2delay 持续不可达、概念板块低价值、有缓存兜底
    # ⇒ 停推送、只记日志。原推送代码注释备查。
    # try:
    #     from app.collectors.jobs import _notify_agent
    #     _notify_agent("板块码桥不完整[%s]" % shape, "%s\n库=%s" % (msg, "stock_tool.db"))
    # except Exception as exc:  # noqa: BLE001  推送失败不能反过来压掉 ERROR 日志
    #     logger.warning("板块码桥不完整告警推送失败: %s", exc)


def fetch_em_board_code_map() -> BoardCodeMap:
    """东财板块列表的 `名称 → BK 码`（**跨源桥**）。失败或空 ⇒ 返回空映射（dict 语义不变）。

    为什么要桥：成分股接口只认东财 `BK` 码，而板块列表自 2026-09-22 起首选
    `同花顺 → 新浪`（码是 `T+md5`）⇒ 两个码空间不相交。板块名是两侧共同字段，
    用它把合成码解析成 `BK` 码，成分股链才走得通。

    2026-09-29 落刀（**真正修好**；commit 082f6e0 那版判据结构上不可能报，见 `BRIDGE_MIN_COMPLETE` 注）：
    ① 分页改「重试 ＋ 续页」（在 `_fetch_boards_em`）：单页失败**不再首败即 break**；
    ② 完整性判据改**自证**（`bridge_min_required`）：不再拿"被截断的首响应 total"当判据；
    ③ 判为不完整 ⇒ `ERROR` ＋ `_notify_agent`，出参挂 `bridge_complete` / `bridge_count`。

    2026-10-01 落刀（**缓存兜底**；派单 `20261001-0755`）：
    ④ 达标 ⇒ 把完整映射落盘（`_persist_board_code_map`，失败只 WARNING、不影响返回值）；
    ⑤ 本次不完整/为空 ⇒ 读盘上最近一次完整映射兜底（**上限 72h**，超时/坏文件/md5 不符即弃）。
       🔴 `bridge_complete` 仍表示「**本次**桥是否完整」——兜底时**保持 False**，缓存事实另挂
       `bridge_cache_used` / `bridge_cache_saved_at` / `bridge_cache_count`，告警文案带出缓存信息。
    """
    global _bridge_last_good
    out = BoardCodeMap()
    try:
        got = _fetch_boards_em()
    except Exception as exc:  # noqa: BLE001  桥不可用不能让成分股链直接崩
        out.bridge_criterion = "取数异常"
        logger.warning("东财板块列表获取失败（跨源桥不可用）: %s", exc)
        extra = "东财板块列表获取异常 %s: %s" % (type(exc).__name__, exc)
        note = _use_cache_fallback(out)   # 桥整个不可用（= 空桥）也走兜底，同「不完整」口径
        _alarm_bridge_incomplete(
            "取数异常", 0, 0, [], out.bridge_criterion,
            extra="%s；%s" % (extra, note) if note else extra,
        )
        return out
    for b in got.boards:
        name = str(b.get("concept_name") or "").strip()
        code = b.get("concept_code")
        if name and is_em_bk_code(code):
            out.setdefault(name, str(code))
    need, criterion = bridge_min_required()
    count_ok = len(got.boards) >= need          # ① 自证：条数对合格线
    pages_ok = not got.failed_pages             # ② 自证：无"重试后仍失败"的页（有洞 ⇒ 必不完整）
    out.bridge_complete = bool(count_ok and pages_ok)
    out.bridge_count = len(got.boards)
    out.bridge_total = got.total
    out.bridge_criterion = criterion
    out.bridge_failed_pages = list(got.failed_pages)
    logger.info(
        "东财板块码桥: %d 个名称 → BK 码（列表 %d 条，合格线 %d，达标=%s；成功 %d 页/失败页 %s；判据=%s）",
        len(out), len(got.boards), need, count_ok, got.pages, got.failed_pages or "无", criterion,
    )
    if out.bridge_complete:
        _bridge_last_good = max(_bridge_last_good, len(got.boards))  # 只由**完整**成功抬高
        _persist_board_code_map(out)   # 只有**完整**映射才落盘（截断快照落进去 = 下次兜底兜出错数）
        return out
    shapes = []
    if got.failed_pages:
        shapes.append("分页失败")
    if not count_ok:
        shapes.append("条数不足")
    note = _use_cache_fallback(out)
    _alarm_bridge_incomplete("+".join(shapes) or "未知", len(got.boards), got.total,
                             got.failed_pages, criterion,
                             extra=note or "本进程无可用缓存兜底（当日按 0 行处理）")
    return out


def _fetch_boards_ths() -> list[dict]:
    """同花顺概念资金流（首选源：一次调用给全字段）。"""
    import akshare as ak

    df = ak.stock_fund_flow_concept(symbol="即时")
    out: list[dict] = []
    for _, r in df.iterrows():
        name = str(r.get("行业", "")).strip()
        if not name:
            continue
        out.append({
            "concept_code": _ths_code(name),
            "concept_name": name,
            "pct_chg": _f(r.get("行业-涨跌幅")),
            "lead_stock": str(r.get("领涨股", "")).strip(),
            "up_down": "",
            "total_mv": None,
            "source": "ths",
        })
    return out


def _fetch_boards_sina() -> list[dict]:
    """新浪概念板块（备用源：涨跌幅 + 领涨股名）。"""
    import akshare as ak

    df = ak.stock_sector_spot(indicator="概念")
    out: list[dict] = []
    for _, r in df.iterrows():
        name = str(r.get("板块", "")).strip()
        if not name:
            continue
        out.append({
            "concept_code": _ths_code(name),
            "concept_name": name,
            "pct_chg": _f(r.get("涨跌幅")) if _f(r.get("涨跌幅")) is not None else None,
            "lead_stock": str(r.get("股票名称", "")).strip(),
            "up_down": "",
            "total_mv": None,
            "source": "sina",
        })
    return out


@retry(max_tries=3)
def _fetch_boards_page(url: str) -> dict:
    """东财概念板块列表 **单页**取数（既有重试口径：3 次指数退避 ＋ 随机抖动 ＋ 按源熔断）。

    连接层失败**抛**（`_em_get(strict=True)` ⇒ `EmClistTransportError`）—— 不抛就走不到
    `@retry`，这正是 2026-09-29 成员链"重试从未生效"的同型病灶，故板块分页按同一口径修。
    满 3 次仍失败由 `_fetch_boards_em` **记录该页并续页**（不是首败即 `break`）。

    熔断独立性：`source_key = app.services.concept_adapter._fetch_boards_page`，
    与成员链（`...fetch_concept_members`）各自计时，一个坏不牵连另一个。
    """
    data = _em_get(url, strict=True)
    if data is None:   # 防御：strict=True 正常不会返回 None
        raise EmClistTransportError("空响应")
    return data


def _fetch_boards_em() -> BoardsFetch:
    """东财概念板块列表（**全量分页 · 重试 ＋ 续页**）。返回 `BoardsFetch`（见该 NamedTuple）。

    2026-09-29 落刀：旧实现"分页首败即 `break`"（有意为之，代价 = 桥被砍成涨幅前 100，
    历史 em 时代每次能取 504）⇒ 改为：
      · 单页走 `_fetch_boards_page`（`@retry(max_tries=3)`），**不得**首败即收摊；
      · 重试后仍失败 ⇒ **记录该页号并续页**（把后面的页也尽力捞回来）；
      · 续页终点 = 短页（`len(rows) < 100`，含 0 行）**或** `len(boards) >= max(自报 total, 硬阈值)`
        —— 自报 total **不得单独**当上界（它偏小时会连第 2 页都不请求）；
      · 连续失败达 `BRIDGE_MAX_PAGE_FAILS` 页 或 到 `BRIDGE_MAX_PAGES` ⇒ 终止分页，
        由 `fetch_em_board_code_map` 按自证判据报「桥不完整 ＋ complete=False」。

    🔴 仍**绝不向上抛**（本函数同时是 `fetch_concept_boards` 的兜底源）：逐页兜住异常，
    返回已取到的部分 —— 否则第一页失败会连已成功的同花顺/新浪行情一起压掉。
    """
    boards: list[dict] = []
    total = 0  # 首次响应（pn=1）的 data.total = 全量条数（仅作分页驱动/诊断）
    failed_pages: list[int] = []
    pages = 0
    consec_fail = 0
    pn = 1
    while pn <= BRIDGE_MAX_PAGES:
        url = (
            f"{_CLIST_URL}?pn={pn}&pz={BRIDGE_PAGE_SIZE}&po=1&np=1&fltt=2&invt=2&fid=f3"
            f"&fs={_CONCEPT_FS}&fields={_BOARD_FIELDS}"
        )
        try:
            data = _fetch_boards_page(url)
        except Exception as exc:  # noqa: BLE001  重试满 / 熔断：**记录并续页**，不首败即 break
            failed_pages.append(pn)
            consec_fail += 1
            logger.warning(
                "东财板块列表第 %d 页重试后仍失败（记录并续页）: %s: %s",
                pn, type(exc).__name__, exc,
            )
            if consec_fail >= BRIDGE_MAX_PAGE_FAILS:
                logger.error("东财板块列表连续 %d 页失败 ⇒ 终止分页（桥将按自证判据判为不完整）",
                             consec_fail)
                break
            pn += 1
            continue
        consec_fail = 0
        pages += 1
        if not isinstance(data, dict):
            break
        page = data.get("data")
        if not isinstance(page, dict):
            break
        rows = page.get("diff") or []
        page_total = int(page.get("total") or 0)
        if pn == 1 and page_total > 0:
            total = page_total
        if not rows:
            break
        for r in rows:
            boards.append({
                "concept_code": str(r.get("f12", "")).strip(),
                "concept_name": str(r.get("f14", "")).strip(),
                "pct_chg": _f(r.get("f3")),
                "lead_stock": str(r.get("f128", "")).strip(),
                "up_down": str(r.get("f136", "")).strip(),
                "total_mv": _f(r.get("f152")),
            })
        if len(rows) < BRIDGE_PAGE_SIZE:
            break   # 短页 = 数据的自然终点（不靠自报 total 定上界）
        # 🔴 **不单独采信自报 total 当分页上界**：09-29 那类"首响应自报偏小"的截断下，
        # 只按 total 收摊会连第 2 页都不去请求（旧实现 `100 >= total` 就在 pn=1 收摊，
        # 全天 0 行 ERROR 的另一条通路）。故上界取 `max(自报 total, 硬阈值)`：
        # 只有**同时**满足"自报已取满"且"不少于硬阈值"才收摊，否则继续续页。
        if page_total and len(boards) >= max(page_total, BRIDGE_MIN_COMPLETE):
            break
        pn += 1
        time.sleep(0.5)  # 节流防封
    logger.info("东财概念板块列表: %d 个（首响应 total=%s；成功 %d 页，失败页 %s）",
                len(boards), total, pages, failed_pages or "无")
    return BoardsFetch(boards, total, failed_pages, pages)


def fetch_concept_boards() -> list[dict]:
    """板块行情列表（**源链**：同花顺 → 新浪 → 东财 clist）。

    2026-09-22 修：东财 push2 全域被风控（亲测 delay/push2/82.push2 全 RemoteDisconnected）
    ⇒ 单源 = 停更（concept_board 曾停在 09-18，屏上「板块行情」把 4 天前的涨幅当今天显示）。
    改源链后任一源可用即不空手；**每次都会 INFO 打出命中的源**，便于事后归因。
    """
    for label, fn in (("同花顺资金流", _fetch_boards_ths), ("新浪概念", _fetch_boards_sina)):
        try:
            rows = fn()
            if rows:
                logger.info("板块行情源=%s: %d 个", label, len(rows))
                return rows
            logger.warning("板块行情源=%s 返回 0 条 ⇒ 试下一源", label)
        except Exception as exc:  # noqa: BLE001
            logger.warning("板块行情源=%s 失败: %s", label, exc)
    logger.warning("板块行情：源链全失败 ⇒ 回退东财 clist（本环境多不通）")
    return _fetch_boards_em().boards   # 2026-09-29：返回值改 NamedTuple ⇒ 取 .boards（仍是 list）


@retry(max_tries=3)
def fetch_concept_members(bk_code: str) -> list[dict]:
    """某东财概念板块成分股（代码/名称/涨幅）。分页间 sleep 加大防封。

    2026-09-29 修（**只动成员链**）：`_em_get` 走 `strict=True` —— 连接层失败**抛**
    `EmClistTransportError`，使本函数的 `@retry(max_tries=3)` 与按源熔断真正生效。
    改前：`_em_get` 吞异常返 `None` ⇒ 首败 `break` 返 `[]` 不抛 ⇒ 重试/熔断**从未生效**
    （全天 21 行 RemoteDisconnected、而「数据源调用失败(第 N/3 次)」0 行）。
    """
    members = []
    pn = 1
    while True:
        url = (
            f"{_CLIST_URL}?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2&fid=f3"
            f"&fs=b:{bk_code}+f:!50&fields=f12,f14,f2,f3"
        )
        data = _em_get(url, strict=True)
        if not data:
            break
        rows = (data.get("data") or {}).get("diff") or []
        if not rows:
            break
        for r in rows:
            members.append({
                "symbol": str(r.get("f12", "")).strip(),
                "name": str(r.get("f14", "")).strip(),
                "pct_chg": _f(r.get("f3")),
            })
        total = (data.get("data") or {}).get("total", 0) or 0
        if len(members) >= total or len(rows) < 100:
            break
        pn += 1
        time.sleep(0.8)  # 分页节流加大（>0.4，防封）
    return members

# ── 2026-12-22 换源：新浪概念成分股（东财 push2delay 长期不可达 → 稳定备用源）──────────
_SINA_CONCEPT_MAP: dict[str, str] = {}


def _sina_concept_label(board_name: str) -> str:
    """按板块名找新浪概念 label（如 华为汽车 → gn_hwqc）。找不到返回空串。"""
    global _SINA_CONCEPT_MAP
    nm = str(board_name or "").strip()
    if not nm:
        return ""
    if not _SINA_CONCEPT_MAP:
        import akshare as ak

        df = ak.stock_sector_spot(indicator="概念")
        for _, r in df.iterrows():
            label = str(r.get("label") or "").strip()
            name = str(r.get("板块") or "").strip()
            if label and name:
                _SINA_CONCEPT_MAP[name] = label
    if nm in _SINA_CONCEPT_MAP:
        return _SINA_CONCEPT_MAP[nm]
    key = nm.replace("概念", "")
    for k, v in _SINA_CONCEPT_MAP.items():
        if k.replace("概念", "") == key:
            return v
    # 宽松匹配：取「互相包含」里名字最长（最具体）的那个，避免 '军工' 之类误配到短词
    cands = [(len(k), v) for k, v in _SINA_CONCEPT_MAP.items()
             if (len(k) >= 2 and (k in nm or nm in k))]
    if cands:
        cands.sort(reverse=True)
        return cands[0][1]
    return ""


@retry(max_tries=2)
def fetch_concept_members_sina(board_name: str) -> list[dict]:
    """新浪概念成分股（东财不可用时的备用源）。返回 [{symbol, name, pct_chg}]。

    2026-12-22：东财 push2delay 直连 RemoteDisconnected、代理 502（自 11-23 起持续 21 天）；
    同花顺在当前 akshare 无「概念成分股」函数。新浪概念可直连（实测 172 个概念）。
    """
    import akshare as ak

    label = _sina_concept_label(board_name)
    if not label:
        return []
    df = ak.stock_sector_detail(sector=label)
    out: list[dict] = []
    for _, r in df.iterrows():
        sym = str(r.get("code", "") or r.get("symbol", "")).strip()
        if sym[:2] in ("sh", "sz", "bj"):
            sym = sym[-6:]
        if not sym or not sym.isdigit():
            continue
        out.append({"symbol": sym, "name": str(r.get("name", "")).strip(),
                    "pct_chg": _f(r.get("changepercent"))})
    return out
