"""东财概念板块成分股服务：采集 → 入库（幂等 upsert）→ 定时入口。

2026-08-26 新增。补充两级进化架构"板块内单独进化"最缺的
「概念板块 → 成分股映射」+ 概念板块当日表现。

数据链：fetch_concept_boards()（概念板块列表）→ fetch_concept_members(bk)（各板块成分股）
→ 入库 concept_board（板块快照）+ concept_member（板块→成分股）。
幂等：按 (concept_code, trade_date)/(concept_code, symbol, trade_date) upsert。
"""
import datetime as dt
import re

from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.concept import ConceptBoard, ConceptMember
from app.services.concept_adapter import (
    fetch_concept_boards,
    fetch_concept_members,
    fetch_em_board_code_map,
    is_em_bk_code,
)

logger = get_logger("concept_service", "data")

# 「部分缺失」告警阈值（DSH 派单 `20260925-2240` §三.3）。
# 立据：09-24 概念板块从 387 掉到 175（覆盖 45%）、concept_daily 从 375 掉到 35（覆盖 9%），
# 而全链只留一行 WARNING、消费面照旧出数 ⇒ 用户看到的是错数。判据必须能红。
COVERAGE_MIN_RATIO = 0.9

# 「绝对下限」判据（DSH 派单 `20260925-2300` §一.3）：**与基线无关**的第二条线。
# 立据：比值判据把「前一日」当基线 ⇒ 一旦 `09-24` 的 175 成了基线，`09-25+` 的缺口
# **永不再响**（175 × 0.9 = 157.5 ⇒ 降到 158 才报）。按源定阈：概念板块历史 386–504，
# 取下限 200（≈ 半量）；概念指数日线稳定 375，取下限 300（= 80%）。
#
# 🔴 2026-09-29 修订：板块下限 **200 → 300**（与写入窗口补跑判据同阈，见下方 `BOARD_CATCHUP_*`）。
# 依据：① `concept_board` **实测**每个健康交易日 = 386/387/504（09-22~09-28 四天 387/386/175/387），
#   取 300 ≈ 健康日的 78%，与比值线 0.9 同量级；200（≈ 52%）对 386 起的源过松 ——
#   09-24 的 175 之外，任何 200–299 的**半量缺口日**在 200 阈下**既不会告警、也不会补跑**。
# ② 与同日 `COVERAGE_ABS_FLOOR_DAILY = 300`（日线稳定 375 取 80%）取同一口径，消除两表阈值分叉。
# ③ 健康日（≥386）**零影响**：不产生假阳。锁定测试同步改为 300（`tests/test_concept_coverage_alarm.py`）。
# ④ 🔴 **数 BK 空间，不数总行数**（2026-09-29 DSH 裁定，同日第二次修订）：阈值仍是 300，但
#   计数口径 = 当日 `concept_code LIKE 'BK%'` 的**行数**（写入端 09-29 起只落 BK，见
#   `update_concept_boards`），**不再**是「当日总行数」。立据：库内尚有历史 T 码行
#   （`T`+md5，同花顺合成码，09-28 实测当日 387 行里 **170 行是 T**；现库 616 行 T），
#   T 行会把**总行数**顶到阈值以上 ⇒ 判「达标」⇒ **不补跑**，把 BK 空间的真实缺口掩住
#   （09-28 就是如此）。BK 码是唯一能与 `concept_member` / `/concept/members` join 的码空间，
#   故判据只认它；T 行既不删也不改（存量数据红线），只在 ERROR 文案里与 BK 数**并列报出**，
#   便于分辨「T 掩护」。
# ⚠️ 2026-12-10（b25）：曾拟把 300 降到 220（理由「实际只有 239、阈值高于真实值」），
# **实测推翻**：concept_board 月度 504(8月)→466(9月)→205(10月)→239(12月) 是**退化**，
# concept_member 只覆盖 5/385、日志报「概念成分股链停摆[源不可达]」+ 148/385 码映射失败
# ⇒ 300 在正确工作，**保持 300 不动**。真问题在数据源，不在阈值。
COVERAGE_ABS_FLOOR_BOARD = 300
COVERAGE_ABS_FLOOR_DAILY = 300


def coverage_alarm(prev_n: int, today_n: int, ratio: float = COVERAGE_MIN_RATIO,
                   floor: int = 0, total_n: int | None = None) -> str | None:
    """纯判据：当日覆盖越线 ⇒ 返回告警文本；否则 `None`。

    **两条线并存、谁先命中报谁**：
    ① **绝对下限**（`floor > 0` 时）：`today_n < floor` 即报 —— **不看基线**，
       故基线缺失（`prev_n <= 0`）时仍然有效；
    ② **比值**：`today_n < prev_n × ratio` 才报；`prev_n <= 0`（库空/首次采集）不出判
       —— 无基线时比值报警恒为假红。

    `total_n`（可选，2026-09-29 DSH 裁定）：当日**总行数**（含非 BK 的 T 码行）。给了就在
    文案尾巴上**并列报出**（BK 行数 / 总行数 / 非 BK 行数）—— 因为判据只数 BK 空间，光报 BK
    数看不出「是不是 T 行把总行数顶上去了、把缺口掩住了」。不给则文案与旧版逐字一致
    （`concept_daily` 那条链不传该参数，行为零变化）。

    约定：比较用严格 `<`；本函数不碰 IO，便于「造输入断言报警 / 改坏判据断言不报」的双向对照。
    """
    def _tail() -> str:
        if total_n is None:
            return ""
        return ("；当日总行数 %d 行（非 BK 码 %d 行，即 T 码等）"
                "⇒ 判据只数 BK 空间（2026-09-29 DSH 裁定）"
                % (int(total_n), max(0, int(total_n) - int(today_n))))

    if floor > 0 and today_n < floor:
        return ("当日 %d 个 < 绝对下限 %d 个（与基线无关），缺口 %d 个"
                % (today_n, floor, floor - today_n)) + _tail()
    if prev_n <= 0:
        return None
    if today_n < prev_n * ratio:
        return ("当日 %d 个 < 前一交易日 %d 个 × %.2f = %.0f 个，缺口 %d 个（覆盖率 %.1f%%）"
                % (today_n, prev_n, ratio, prev_n * ratio,
                   prev_n - today_n, 100.0 * today_n / prev_n)) + _tail()
    return None


def coverage_check_applicable(date: str) -> bool:
    """覆盖判据**只在交易日**成立。

    🔴 2026-09-25 实测踩坑（本轮自曝）：07:2x 版本判据直接跑在 `update_concepts` 末尾，
    而 `update_market_struct` 是**每日** 16:20 触发（不像概念板块链有 `is_trade_day` 门），
    ⇒ 非交易日 `today_n = 0` 命中 `0 < 375 × 0.9` ⇒ **误报并真推了一次 PushPlus**。
    非交易日的「当日 0 行」是**预期**，不是缺失 ⇒ 必须在判据之外先过这道门。
    """
    from app.utils.trade_calendar import is_trade_day

    return bool(is_trade_day(date))


def _prev_day_coverage(db, model, today: str) -> tuple[str, int, str]:
    """`today` 之前最近一个有数据的交易日的 `(日期, 板块数, 源)`；无则 `("", 0, "")`。"""
    prev_date = db.execute(
        select(func.max(model.trade_date)).where(model.trade_date < today)
    ).scalar()
    if not prev_date:
        return "", 0, ""
    n = db.execute(
        select(func.count(func.distinct(model.concept_code)))
        .where(model.trade_date == prev_date)
    ).scalar() or 0
    src = ""
    if hasattr(model, "source"):
        src = db.execute(
            select(func.group_concat(func.distinct(model.source)))
            .where(model.trade_date == prev_date)
        ).scalar() or ""
    return str(prev_date), int(n), str(src)


def warn_if_undercovered(db, model, today: str, today_n: int,
                         src_today: str = "", label: str = "概念板块",
                         floor: int = 0, total_n: int | None = None,
                         push: bool = True) -> str | None:
    """覆盖不足 ⇒ 打 `ERROR` ＋ 推送（不是一行 `WARNING`）；返回告警文本供回执引用。

    与 `v1.8.72①`（任务时点 vs 数据源就绪刻）同族的现场判据：不区分「换源」与「采集中断」
    就会反复误判，故告警文本**必带两日各自的源标签**，源不同时额外点明。

    `floor` = 绝对下限（见 `coverage_alarm`），与比值判据**并存**。
    `total_n` = 当日总行数（可选，转发给 `coverage_alarm` ⇒ 文案里 BK 数与总数并列）；
    `today_n` 传的是**判据口径的当日数**（`concept_board` = BK 行数，见 `board_coverage_count`）。
    """
    prev_date, prev_n, prev_src = _prev_day_coverage(db, model, today)
    msg = coverage_alarm(prev_n, today_n, floor=floor, total_n=total_n)
    if not msg:
        return None
    tip = ""
    if prev_src and src_today and prev_src != src_today:
        tip = "；⚠ 源已切换（%s → %s）⇒ 请先区分「换源」与「采集中断」" % (prev_src, src_today)
    logger.error(
        "🔴 %s覆盖不足（部分缺失）: %s；对比日=%s（源=%s）· 当日源=%s%s",
        label, msg, prev_date, prev_src or "?", src_today or "?", tip,
    )
    # 2026-12-11（b26 推送总账）：`push=False` 时只记 ERROR、不推送。
    # 用途：概念日线覆盖（16:20 市场结构采集）与概念板块覆盖（21:00 刷新）**是同一件事**，
    # 原来两个任务各推一次 ⇒ 一天两条重复告警。现只让 21:00 那条推，16:20 只记日志。
    if not push:
        return msg
    try:  # 懒导入：jobs 在函数级反向依赖本模块，模块级导入会成环
        from app.collectors.jobs import _notify_agent

        _notify_agent(
            "%s覆盖不足" % label,
            "%s\n对比日 %s（源=%s，%d 个）· 当日源=%s%s\n库=%s"
            % (msg, prev_date, prev_src or "?", prev_n, src_today or "?", tip, "stock_tool.db"),
        )
    except Exception as exc:  # noqa: BLE001  推送失败不能反过来压掉 ERROR 日志
        logger.warning("%s覆盖告警推送失败: %s", label, exc)
    return msg


# ── 写入窗口韧性：21:00 之后不足 ⇒ 21:30 / 22:00 各兜一次（2026-09-29 立据）──────────
# 立据（本单背景，已定位勿重查）：`concept_board` 的**唯一写盘路径**
#   `update_concept_boards()` ← `run_concept_refresh()` ← `job_daily_check`
#   （`scheduler.py` `CronTrigger(hour=21, minute=0)`）；`job_concept_refresh` **未注册进 scheduler**。
#   ⇒ **21:00 那一次失败或写不完整，当天就没有第二个窗口**（历史写盘时刻均为 21:00:0x；
#   09-21 有「交易日整天 0 行」先例）。故：不足 ⇒ 21:30 / 22:00 各兜一次（最多 2 次）。
BOARD_CATCHUP_MAX_ATTEMPTS = 2


def _catchup_state_path():
    """补跑台账落点：**与 DB 文件同目录**（`concept_board_catchup_state.json`）。

    为什么不落 `DATA_DIR`：`tests/conftest.py` 只改绑 `DATABASE_URL`（不改 `STOCKTOOL_DATA_DIR`）
    ⇒ 落 `DATA_DIR` 会让**跑测试写进生产 data/**。跟 DB 同目录则测试自动隔离到测试库旁边。
    """
    from pathlib import Path

    try:
        from app.core.config import settings

        url = str(getattr(settings, "database_url", "") or "")
        if "///" in url:
            db_path = Path(url.split("///", 1)[1])
            if db_path.name and db_path.name != ":memory:":
                return db_path.with_name("concept_board_catchup_state.json")
    except Exception:  # noqa: BLE001  拿不到配置就退回 data/（不影响主判据）
        pass
    from app.core.config import DATA_DIR

    return Path(DATA_DIR) / "concept_board_catchup_state.json"


def _load_catchup_state(today: str) -> dict:
    """读当日台账；文件缺失/损坏一律当作「今天还没试过」（不抛，不阻断补跑）。"""
    import json

    st = {}
    try:
        data = json.loads(_catchup_state_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get(today), dict):
            st = data[today]
    except Exception:  # noqa: BLE001
        st = {}
    return {"attempts": int(st.get("attempts") or 0), "last": st.get("last") or {}}


def _save_catchup_state(today: str, st: dict) -> None:
    """写台账（只留当天 ⇒ 文件不无限长大）；写失败只留痕，不影响补跑结论。"""
    import json

    p = _catchup_state_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:  # noqa: BLE001
        data = {}
    data = {k: v for k, v in data.items() if k == today}
    data[today] = st
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.warning("概念板块写入窗口台账写盘失败: %s", exc)


def board_coverage_count(db, today: str) -> int:
    """当日 `concept_board` 中 **BK 码行数** = **判据口径**（阈值 `COVERAGE_ABS_FLOOR_BOARD`）。

    🔴 2026-09-29 DSH 裁定（本单）：**从「当日总行数」改为「当日 `concept_code LIKE 'BK%'`
    的行数」**。立据：库内尚有历史 T 码行（`T`+md5；09-28 当天 387 行里 **170 行是 T**），
    T 行会把总行数顶到阈值 300 以上 ⇒ 判「达标」⇒ 不补跑，**掩住 BK 空间的真实缺口**。
    BK 码是唯一能与 `concept_member` / `/concept/members` join 的码空间，故达标判定只认它。

    为什么直接数行数、不做 `COUNT(DISTINCT concept_code)`：`(concept_code, trade_date)` 是
    唯一键 ⇒ **行数 = 码数**，distinct 是多余的（原实现亦如此）。
    """
    return int(db.execute(
        select(func.count(ConceptBoard.id)).where(
            ConceptBoard.trade_date == today,
            ConceptBoard.concept_code.like("BK%"),
        )
    ).scalar() or 0)


def board_total_count(db, today: str) -> int:
    """当日 `concept_board` **总行数**（含非 BK 的 T 码行）—— **只进告警文案**，不进判据。

    存在的理由：判据只数 BK 空间后，光看 BK 数看不出「是缺口」还是「BK 被 T 行掩护过」，
    故 ERROR 里 BK 行数 / 总行数**并列给**（本单验收判据 A 的抓取点）。
    """
    return int(db.execute(
        select(func.count(ConceptBoard.id)).where(ConceptBoard.trade_date == today)
    ).scalar() or 0)


def board_duplicate_groups(db, today: str) -> int:
    """当日重复组数（按码分组里 >1 行的组）—— 幂等自证用。唯一键保证常态为 0。"""
    sub = (
        select(ConceptBoard.concept_code)
        .where(ConceptBoard.trade_date == today)
        .group_by(ConceptBoard.concept_code)
        .having(func.count() > 1)
        .subquery()
    )
    return int(db.execute(select(func.count()).select_from(sub)).scalar() or 0)


def board_catchup_decision(today_bk_n: int, floor: int, attempts_done: int,
                           max_attempts: int = BOARD_CATCHUP_MAX_ATTEMPTS) -> tuple[bool, str]:
    """纯判据：**要不要补跑**。返回 `(should_run, reason)`。

    ⚠ 入参 `today_bk_n` 必须是 **BK 码行数**（`board_coverage_count`），**不是总行数**
    —— 2026-09-29 DSH 裁定：T 行不许再顶达标（本函数语义纯判据，口径由调用方保证；
    参数名即口径声明）。

    三条闸（顺序即优先级）：
    ① 达标（`today_bk_n >= floor`）⇒ 不跑 —— **阴性对照就靠这一条**（BK 写满 387 不许补跑）；
    ② 次数用满（`attempts_done >= max_attempts`）⇒ 不跑 —— 「最多 N 次」；
    ③ 其余 ⇒ 跑。

    刻意做成纯函数：便于「造输入断言必跑 / 把判据改坏（写反）断言必须不跑」双相对照。
    位置参数调用不受本次改名影响（全仓仅 `run_board_catchup` ＋ 测试两处调用点）。
    """
    if today_bk_n >= floor:
        return False, "达标"
    if attempts_done >= max_attempts:
        return False, "已达上限"
    return True, "不足"


def run_board_catchup(today: str = "", force: bool = False) -> dict:
    """21:30 / 22:00 写入窗口兜底：当日 `concept_board` 不足 ⇒ **重跑一次写盘**。

    幂等：写盘走 `update_concept_boards()` 的 upsert（键 = `(concept_code, trade_date)`）
    ⇒ 同日重复写**不产生重复行**（写后自证 `board_duplicate_groups == 0`）。

    `force=True` 只跳过「达标即不跑」那一闸（供验收造第 2 次**真实写入**），不跳过次数上限。
    返回 dict（每条读数都进日志，便于事后按日复盘）。
    """
    today = today or dt.date.today().isoformat()
    if not coverage_check_applicable(today):
        logger.info("非交易日（%s），跳过概念板块写入窗口补跑", today)
        return {"action": "skip", "reason": "non_trade_day", "today": today}

    st = _load_catchup_state(today)
    db = SessionLocal()
    try:
        # 🔴 判据口径 = **BK 码行数**（2026-09-29 DSH 裁定）；总行数**只**为文案并列报出。
        n_before = board_coverage_count(db, today)
        n_total_before = board_total_count(db, today)
        src = db.execute(
            select(func.group_concat(func.distinct(ConceptBoard.source)))
            .where(ConceptBoard.trade_date == today)
        ).scalar() or ""
    finally:
        db.close()

    should, why = board_catchup_decision(n_before, COVERAGE_ABS_FLOOR_BOARD, st["attempts"])
    if force and why == "达标":
        should, why = True, "force"
    if not should:
        logger.info("概念板块写入窗口判据：当日 BK 码行数 %d（总行数 %d）· 阈值 %d · 已试 %d/%d 次"
                    " ⇒ 不补跑（%s）",
                    n_before, n_total_before, COVERAGE_ABS_FLOOR_BOARD, st["attempts"],
                    BOARD_CATCHUP_MAX_ATTEMPTS, why)
        return {"action": "skip", "reason": why, "today": today, "n_before": n_before,
                "n_total": n_total_before,
                "attempts": st["attempts"], "floor": COVERAGE_ABS_FLOOR_BOARD}

    attempt = st["attempts"] + 1
    # 🔴 覆盖度不足：**ERROR 写明两个数**（BK 行数 / 总行数，不是一行 WARNING）—— 判据只数
    # BK 空间（2026-09-29 DSH 裁定），并列报总行数才能一眼分辨「T 行掩护」。这行是
    # **可红判据**的抓取点（grep `写入窗口覆盖不足`）。
    logger.error("🔴 概念板块写入窗口覆盖不足：当日 BK 码行数 %d < 阈值 %d"
                 "（当日总行数 %d 行，其中非 BK 码 %d 行＝T 码等 ⇒ 旧口径按总行数会误判达标、"
                 "把 BK 缺口掩住；源=%s）⇒ 触发第 %d/%d 次补跑（21:30 / 22:00 窗口）",
                 n_before, COVERAGE_ABS_FLOOR_BOARD, n_total_before,
                 max(0, n_total_before - n_before), src or "?", attempt,
                 BOARD_CATCHUP_MAX_ATTEMPTS)
    db = SessionLocal()
    try:  # 复用既有告警通道（ERROR ＋ `_notify_agent` 推送），不另造第二条告警面
        warn_if_undercovered(db, ConceptBoard, today, n_before, src,
                             floor=COVERAGE_ABS_FLOOR_BOARD, total_n=n_total_before)
    finally:
        db.close()

    res = update_concept_boards()

    db = SessionLocal()
    try:
        n_after = board_coverage_count(db, today)
        n_total_after = board_total_count(db, today)
        dup = board_duplicate_groups(db, today)
    finally:
        db.close()

    st["attempts"] = attempt
    st["last"] = {"n_before": n_before, "n_after": int(n_after),
                  "n_total_before": n_total_before, "n_total_after": int(n_total_after),
                  "dup_groups": int(dup), "at": _now(), "source": src,
                  "caliber": "bk", "writer": res}
    _save_catchup_state(today, st)
    if int(n_after) < COVERAGE_ABS_FLOOR_BOARD:
        logger.error("🔴 概念板块写入窗口补跑后**仍不足**：当日 BK 码行数 %d < 阈值 %d"
                     "（当日总行数 %d 行，其中非 BK 码 %d 行＝T 码等；第 %d/%d 次尝试，源=%s）"
                     "⇒ 交给下一个窗口；两窗用尽仍不足须人工介入",
                     n_after, COVERAGE_ABS_FLOOR_BOARD, n_total_after,
                     max(0, int(n_total_after) - int(n_after)), attempt,
                     BOARD_CATCHUP_MAX_ATTEMPTS, src or "?")
    logger.info("概念板块写入窗口补跑完成：BK 行数 %d → %d（总行数 %d → %d，第 %d/%d 次），重复组=%d",
                n_before, n_after, n_total_before, n_total_after, attempt,
                BOARD_CATCHUP_MAX_ATTEMPTS, dup)
    return {"action": "ran", "reason": why, "today": today, "attempt": attempt,
            "n_before": int(n_before), "n_after": int(n_after),
            "n_total_before": int(n_total_before), "n_total_after": int(n_total_after),
            "dup_groups": int(dup),
            "floor": COVERAGE_ABS_FLOOR_BOARD, "writer": res}


def _now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _exists(db, model, **filters) -> bool:
    return db.query(model.id).filter_by(**filters).first() is not None


def _dedupe_boards(boards: list[dict]) -> list[dict]:
    """按 concept_code 去重（东财 clist 分页偶发重复板块码，如 BK0706 出现两次，
    而 SessionLocal autoflush=False → 重复 add 同一 (concept_code, trade_date) 会 UNIQUE 冲突）。"""
    seen: set[str] = set()
    out = []
    for b in boards:
        code = b.get("concept_code")
        if code and code not in seen:
            seen.add(code)
            out.append(b)
    return out


def _dedupe_by_write_key(rows: list[dict]) -> list[dict]:
    """按**写入键** `concept_code`（此路径上 = 东财 BK 码）去重，保留首行。

    为什么另立一条（member 侧同族修法的第 2 步）：写入端由「板块列表自身码」改成 BK 码后，
    去重键**也必须跟着换**——同一 BK 若被两行（例如分页重复、或桥把两个板块名映到同一码）带进来，
    `SessionLocal(autoflush=False)` 下重复 `db.add` 同一 `(concept_code, trade_date)` 在 commit 时
    直接撞 UNIQUE。`_dedupe_boards` 只按原始码去重，抓不到"原始码不同、BK 相同"这一类。
    """
    seen: set[str] = set()
    out: list[dict] = []
    for b in rows:
        code = str(b.get("concept_code") or "")
        if code and code not in seen:
            seen.add(code)
            out.append(b)
    return out


def resolve_boards_to_bk(boards: list[dict], em_map=None) -> tuple[list[dict], dict]:
    """把板块列表的**写入码归一为东财 BK 码**（与 `concept_member` 同一码空间）。

    口径**照抄 member 侧**（`update_concept_members` 的 `resolved/bk` 段，不许自创第三口径）：
    - 列表码已是东财码 ⇒ 直接用（**不碰桥** —— 既省一次网络调用，也让测试不必联网）；
    - 否则过**跨源桥**（板块名 → BK 码），源链 `同花顺/新浪` 的 `T+md5` 合成码只能这样解；
    - 桥也解不出 ⇒ **按既有「无法映射」口径处理：该板块当日不可写**（**绝不落 T 码入库**）。
      理由同 member 侧：`concept_board` 与 `concept_member` 要 `/concept/boards → /concept/members`
      join 得上，混形状入库 = 跨日 join 与板块口径进化静默 0 行（09-28 那批 T 行的成因）。

    返回 `(resolved, diag)`；`resolved` 每项 = 入参 dict 的**浅拷贝**（只把 `concept_code`
    换成 BK 码，另留 `bk`），**不改调用方拿到的原 dict**（`update_concept_members` 共用同一份
    `_dedupe_boards(fetch_concept_boards())`，就地改写会串台）。

    `diag` = `{"raw", "resolved", "dropped", "dropped_samples", "dropped_shapes",
    "unresolved", "unresolved_samples", "unresolved_shapes", "unresolved_sources"}`，
    给调用点落日志用（member 侧教训：告警面必须自带 shapes ＋ 样本）。
    """
    rows = [b for b in boards if str(b.get("concept_code") or "")]
    need_bridge = any(not is_em_bk_code(b.get("concept_code")) for b in rows)
    if need_bridge and em_map is None:
        em_map = fetch_em_board_code_map()
    em_map = em_map or {}

    pre: list[tuple[dict, str, str]] = []   # (原始行, 列表自身码, 期望写入码)
    for b in rows:
        code = str(b.get("concept_code") or "")
        bk = code if is_em_bk_code(code) else str(em_map.get(str(b.get("concept_name") or "").strip(), "") or "")
        pre.append((b, code, bk))

    # 2026-12-16 全量审查修：原顺序 bug —— unresolved 从 good 里筛 `not p[2]`，但 good 已要求
    #   is_bk_shape(空串)=False ⇒ unresolved 恒为空；空码被算进 dropped 并误报"码空间守卫失败"。
    #   正确：空码=无法映射(unresolved)；有码但形状不符=dropped(形状守卫)。
    unresolved = [p for p in pre if not p[2]]
    dropped = [p for p in pre if p[2] and not is_bk_shape(p[2])]
    good = [p for p in pre if is_bk_shape(p[2])]
    resolved_raw = good

    out: list[dict] = []
    for b, _code, bk in resolved_raw:
        nb = dict(b)
        nb["bk"] = bk
        nb["concept_code"] = bk
        out.append(nb)

    diag = {
        "raw": len(rows), "resolved": len(out),
        # 「剔除」只含**非法形状**（能落却不合法）：与「无法映射」分开计数，否则归因会串。
        "dropped": len({(bk or c) for _b, c, bk in dropped}),
        "dropped_samples": sorted({(bk or c) for _b, c, bk in dropped})[:5],
        "dropped_shapes": bk_shape_census([(bk or c) for _b, c, bk in dropped]),
        "unresolved": len({c for _b, c, _bk in unresolved}),
        "unresolved_samples": sorted({c for _b, c, _bk in unresolved})[:5],
        "unresolved_shapes": bk_shape_census([c for _b, c, _bk in unresolved]),
        "unresolved_sources": sorted({str(b.get("source") or "?") for b, _c, _bk in unresolved}),
    }
    return out, diag


def update_concept_boards() -> dict:
    """采集概念板块列表并入库（**写入端只落东财 BK 码**）。返回 {boards, ...}。

    修复（2026-08-28）：同日二次刷新时走"更新"分支——此前把 _exists(布尔) 当 ORM 行用，
    当天已有板块行(如手动刷新/早间采集)时 exist=True → True.concept_name 报 AttributeError。
    改为直接查询 ORM 行。

    🔴 2026-09-29（本单）：写入端从「板块列表自身码」改成**该板块的东财 BK 码**（同 member 侧
    `0006dab` 口径）。此前只要同花顺领先（源链自 09-22 起首选 `同花顺 → 新浪`），这里就会落
    `T+md5` 合成码 ⇒ `concept_board` 与 `concept_member` 两表错位（09-22/23/24/28 共 652 行 T 行）。
    同批同步的三处（member 侧教训：只改写入行 = 同日第二跑撞 UNIQUE / 报假"停摆"）：
    ① 写入码 → `bk`；② `_exists`/upsert 唯一键 (`concept_code`,`trade_date`) → `bk`；
    ③ 去重键另立 `_dedupe_by_write_key`（原始码去重抓不到"原始码不同、BK 相同"）。
    """
    raw = _dedupe_boards(fetch_concept_boards())
    boards, diag = resolve_boards_to_bk(raw)
    boards = _dedupe_by_write_key(boards)   # BK 码去重（分页重复/多板块名映同一码）
    today = dt.date.today().isoformat()

    # 告警面（ERROR 必须写明 shapes ＋ 样本，member 侧 09-28 的教训）：两种"没写进去"分开报，
    # 归因方向不同 —— 非法形状 = 上游给了不能入库的码；解不出 = **桥不可用**（当日不可写）。
    if diag["dropped"]:
        logger.error(
            "🔴 码空间守卫失败（board 写入端）：%d 个板块的**写入码**不是东财 BK 形状 `%s`"
            "（shapes=%s；样本=%s）⇒ 本批剔除、不写 concept_board（宁缺毋滥）",
            diag["dropped"], BK_CODE_SHAPE, diag["dropped_shapes"], diag["dropped_samples"],
        )
    if diag["unresolved"]:
        logger.error(
            "🔴 板块码无法映射（board 写入端）：%d/%d 个板块解析不出东财 BK 码"
            "（源=%s；shapes=%s；样本=%s）⇒ 按既有「无法映射」口径**当日不可写**，"
            "不落 T 码入库（与 concept_member 同一码空间）",
            diag["unresolved"], diag["raw"], ",".join(diag["unresolved_sources"]) or "?",
            diag["unresolved_shapes"], diag["unresolved_samples"],
        )
    if not boards:
        # **不许静默**：全量解不出（09-29 实况：东财 clist 502 ⇒ 桥 0 个）会走到这里，
        # 与「本来就没有板块」在日志上必须分得开（member 侧形态甲的教训）。
        logger.error(
            "🔴 概念板块写入端：本次可写板块数为 0（原始 %d 个，剔除 %d，无法映射 %d）"
            "⇒ 本日 concept_board 不会新增行；覆盖判据会独立报缺口",
            diag["raw"], diag["dropped"], diag["unresolved"],
        )

    db = SessionLocal()
    try:
        inserted = updated = 0
        for b in boards:
            bk = b["concept_code"]          # ← 写入码 = 东财 BK 码（唯一键/查询键同此值）
            exist = (
                db.query(ConceptBoard)
                .filter(
                    ConceptBoard.concept_code == bk,
                    ConceptBoard.trade_date == today,
                )
                .first()
            )
            data = {
                "concept_code": bk,
                "concept_name": b.get("concept_name", ""),
                "trade_date": today,
                "pct_chg": b.get("pct_chg"),
                "lead_stock": b.get("lead_stock", ""),
                "up_count": None,  # 待成分股聚合
                "down_count": None,
                "total_mv": b.get("total_mv"),
                "main_inflow": None,
                "source": b.get("source", "em"),   # 2026-09-22：源链命中哪家就记哪家
                "created_at": _now(),
            }
            if exist:
                exist.concept_name = data["concept_name"]
                exist.pct_chg = data["pct_chg"]
                exist.lead_stock = data["lead_stock"]
                exist.total_mv = data["total_mv"]
                updated += 1
            else:
                db.add(ConceptBoard(**data))
                inserted += 1
        db.commit()
        logger.info("概念板块入库: 新增 %d, 更新 %d（写入码=东财 BK；原始 %d 个 → 可写 %d，"
                    "剔除 %d，无法映射 %d）",
                    inserted, updated, diag["raw"], len(boards),
                    diag["dropped"], diag["unresolved"])
        # 「部分缺失」显式告警（DSH `20260925-2240` §三.3）：**取库内当日实数**，
        # 不取本次拉取条数 —— 用户看到的是库里的覆盖，二次刷新可能只补一部分。
        # 🔴 2026-09-29 DSH 裁定：这里的当日数**改成 BK 码行数**（判据口径与写入窗口补跑
        # 同口径，`board_coverage_count`），总行数只进文案 —— 否则 21:00 这条判据仍会被
        # 存量 T 行顶过阈值而静默（与补跑判据分叉成两个口径）。
        n_today = board_coverage_count(db, today)
        n_total_today = board_total_count(db, today)
        src_today = next((b.get("source", "") for b in boards if b.get("source")), "")
        if coverage_check_applicable(today):
            warn_if_undercovered(db, ConceptBoard, today, int(n_today), src_today,
                                 floor=COVERAGE_ABS_FLOOR_BOARD, total_n=int(n_total_today))
        else:
            logger.info("非交易日（%s），跳过概念板块覆盖判据", today)
        return {"boards": len(boards), "inserted": inserted, "updated": updated,
                # ⚠ `covered` 语义自 2026-09-29 起 = **BK 码行数**（判据口径）；总行数另立新字段。
                "covered": int(n_today), "covered_total": int(n_total_today),
                # 码空间读数（2026-09-29 新增字段，既有字段一字未改）：`bk_dropped` = 形状守卫剔除，
                # `bk_unresolved` = 桥解不出而当日不可写（**不是**落 T 码的了）。
                "bk_resolved": len(boards), "bk_dropped": diag["dropped"],
                "bk_unresolved": diag["unresolved"], "raw": diag["raw"]}
    finally:
        db.close()


def _stall_shape(n_fail: int, n_batch: int, err: str = "") -> tuple[str, str]:
    """停摆**归因分叉**（纯函数：便于「造输入断言 / 把判据改坏断言必须红」双向对照）。

    - `n_batch > 0 and n_fail >= n_batch` ⇒ **源不可达**（连接层失败：重试满或熔断快速失败）；
    - 否则 ⇒ **码空间或接口改版**（HTTP 200 但 `rows=0` —— 码空间不相交的症状是**空集而非异常**）。

    ⚠️ 这条分叉是 2026-09-29 立据的：09-29 全天 21 行 `RemoteDisconnected`（源不可达）却被
    旧文案写成「码空间错 / 接口改版」⇒ **归因指错方向的告警比没有告警更贵**（会把人带去查码空间）。
    判据本身刻意做成纯函数：改坏（写反）时下游断言必须红。
    """
    if n_batch > 0 and n_fail >= n_batch:
        return ("源不可达",
                "源不可达（%d/%d 个板块请求失败；首因 %s）" % (n_fail, n_batch, err or "?"))
    return ("码空间或接口改版",
            "码空间或接口改版（全 HTTP 200 但 rows=0；%d/%d 个板块请求传输失败）"
            % (n_fail, n_batch))


def _alarm_member_stall(shape: str, reason: str, n_batch: int, n_boards: int, today: str) -> None:
    """成分股链停摆 ⇒ `ERROR` ＋ 推送（判据本体，调用点见 `update_concept_members` 尾）。

    `shape` = **形态关键词**（`源不可达` / `码空间或接口改版` / `板块列表源链全挂` / `码桥不可用`），
    必须同时出现在**推送标题**里：去重键 = `push_message` 的 `f"{日期}:{title}"`（同日同标题，
    2026-09-29 恢复该语义），形态变了而标题不变 ⇒ 会被压成一条
    （09-28 16:00–22:00 的 12 次失败被压成 1 条）。
    """
    logger.error(
        "🔴 概念成分股链停摆[%s]: %s · 本批可采 %d 个 / 全量 %d 个 · 归属日 %s",
        shape, reason, n_batch, n_boards, today,
    )
    # 2026-10-16 降级（老大拍板）：东财 push2delay 持续不可达、概念板块低价值、有缓存兜底
    # ⇒ 停推送、只记日志。原推送代码注释备查。
    # try:
    #     from app.collectors.jobs import _notify_agent
    #     _notify_agent(
    #         "概念成分股链停摆[%s]" % shape,
    #         "%s\n本批可采 %d 个 / 全量 %d 个 · 归属日 %s · 库=%s"
    #         % (reason, n_batch, n_boards, today, "stock_tool.db"),
    #     )
    # except Exception as exc:  # noqa: BLE001  推送失败不能反过来压掉 ERROR 日志
    #     logger.warning("概念成分股停摆告警推送失败: %s", exc)


# ── 码空间守卫（2026-09-29 立据 · 写入端只落东财 BK 码）─────────────────────────
# 立据：`concept_member.concept_code` 的列注释（`models/concept.py:50`）与 `concept_board`
# 都是「东财 BK 码」，两表要 `/concept/boards → /concept/members` join 得上；而 09-28 15:00
# 起这一列被写成**板块列表自身码**（ths/sina 的 `T+md5(名)[:8]`）⇒ 两表错位、跨日消费静默
# 0 行（1292 行 / 23 码）。写入端已回改成 `bk`；本守卫再把「落库的键必须是 `^BK\d+$`」
# 变成**每次采集都自证的断言** —— 09-28 能悄悄累积 1292 行，就是因为全链没有一步检查形状。
BK_CODE_SHAPE = r"^BK\d+$"   # `concept_member` / `concept_board` 两表 concept_code 的唯一合法形状
_BK_CODE_RE = re.compile(BK_CODE_SHAPE)


def is_bk_shape(concept_code) -> bool:
    """写入码形状判据：必须匹配 `^BK\\d+$`（列注释口径）。

    与 `concept_adapter.is_em_bk_code` 的分工：后者是**源头判据**（"这个列表码已经是东财码吗"，
    决定要不要过桥），本函数是**写入前的自证**（"此刻要落库的键真是 BK 吗"）—— 两者独立，
    改坏一处不会互相掩护。刻意做成纯函数：便于「造输入断言必红 / 把判据改坏断言必须不红」双相对照。
    """
    return bool(_BK_CODE_RE.match(str(concept_code or "")))


def bk_shape_census(codes) -> dict:
    """把一批码归类成 shapes 直方图（守卫 ERROR 要「写明 shapes/样本」，不是一句"有非法码"）。

    标签刻意**指出来源**（`T+md5` = ths/sina 合成码）：看见标签就知道该去查哪条链 ——
    这正是 09-28 那晚的反面教训（当时告警面一个字都没有，只能靠人事后翻日志）。
    """
    out: dict[str, list[str]] = {}
    for c in codes:
        s = str(c or "")
        if not s:
            label = "空码"
        elif is_bk_shape(s):
            label = "BK+数字(合法)"
        elif s.startswith("T") and len(s) == 9:
            label = "T+md5(ths/sina 合成码)"
        elif s.startswith("BK"):
            label = "BK 前缀但非 BK+数字"
        else:
            label = "其它形状"
        out.setdefault(label, []).append(s)
    return out


def update_concept_members(max_boards: int = 20, trade_date: str = "") -> dict:
    """增量采集**未覆盖**概念板块的成分股并入库（分批推进，防封）。

    max_boards: 本批采集的板块数上限（默认 20，分批慢慢补全 504 个）。
    trade_date: 采集归属日，默认今天。
    增量逻辑：查询该日已采集成分股的 concept_code 集合，从全部概念板块中排除已采的，
    取"未覆盖"的前 max_boards 个采集 —— 多次调用可逐步覆盖所有板块，且不重复请求已采板块。
    返回 {boards, members, covered, total, remaining}。
    """
    import time

    from sqlalchemy import func, select

    from app.models.concept import ConceptMember

    today = trade_date or dt.date.today().isoformat()
    boards = _dedupe_boards(fetch_concept_boards())  # 全量概念板块（涨幅降序，已去重）
    # 跨源桥（2026-09-25 修 · 派单 `20260925-2300` §一.1）：板块源链自 09-22 起首选
    # `同花顺 → 新浪`，它们的码是 `T + 名称 md5`；而成分股接口**只认东财 BK 码**
    # （实测 `fs=b:T810bb79e` ⇒ `total=None, rows=0`，**空集而不是异常**）⇒ 两个码空间不相交。
    # 旧代码只有一句 `if not startswith("BK"): continue` ⇒ 每批必 `0` 命中且**无计数无告警**
    # ⇒ 静默停摆 3 个交易日（09-23/24/25）。桥 = **板块名**（两侧同源字段）。
    em_map = fetch_em_board_code_map()
    # 2026-09-29：桥完整性随出参上报（**只加字段、不改既有字段**）。读数挂在映射对象的属性上
    # （`BoardCodeMap`，dict 契约不变）⇒ monkeypatch 成普通 dict 的测试取保守缺省 False。
    bridge_complete = bool(getattr(em_map, "bridge_complete", False))
    bridge_count = int(getattr(em_map, "bridge_count", len(em_map)))
    db = SessionLocal()
    try:
        resolved = []  # [(板块, 板块列表自身码, 拉取用 BK 码 = 写入用码)]
        for b in boards:
            code = str(b.get("concept_code") or "")
            if not code:
                continue
            bk = code if is_em_bk_code(code) else em_map.get(str(b.get("concept_name") or "").strip(), "")
            resolved.append((b, code, bk))
        unresolvable = [b for b, _c, bk in resolved if not bk]
        # 当日已采集成分股的板块集合（写入端只落 BK ⇒ 正常是 BK 空间；兼容 09-28 那批 T 行）
        covered_codes = set(
            db.execute(
                select(ConceptMember.concept_code)
                .where(ConceptMember.trade_date == today)
                .distinct()
            ).scalars().all()
        )
        # 待采集 = 可拉到成分股、且当日未采过的板块（按**写入码 = `bk`** 去重）
        # `code` 那一半只作**旧码空间兼容**：09-28/09-29 已落下的 T 行若不认，同一批股票会在
        # T 与 BK 两个空间各落一行（同日重复覆盖、且覆盖计数虚高）。
        seen: set[str] = set()
        pending = []
        for b, code, bk in resolved:
            if bk and bk not in covered_codes and code not in covered_codes and bk not in seen:
                seen.add(bk)
                pending.append((b, code, bk))
        # ── 码空间守卫（**写入前** · 见文件上部 `is_bk_shape`）──────────────────
        # 不符 ⇒ ① `ERROR` 写明 shapes ＋ 样本；② 把这些板块**从本批剔除**（不写入）。
        # 处置口径选择的理由：本模块既有容错是**逐板块**的（单板块传输失败 `n_fail += 1`
        # 后 `continue`，见下），整批中止反而会连带丢掉同批已成功取到的其余板块；且被剔除的
        # 板块**不占本批名额**（否则 20 个名额每轮都被同一个坏码吃掉）。
        bad_codes = sorted({bk for _b, _c, bk in pending if not is_bk_shape(bk)})
        if bad_codes:
            logger.error(
                "🔴 码空间守卫失败：%d 个板块的**写入码**不是东财 BK 形状 `%s`（shapes=%s；样本=%s）"
                "⇒ 本批跳过这些板块，不写 concept_member（宁缺毋滥：混形状入库会让"
                "`/concept/boards → /concept/members` 与板块口径进化静默错位）",
                len(bad_codes), BK_CODE_SHAPE, bk_shape_census(bad_codes), bad_codes[:5],
            )
            pending = [(b, c, bk) for b, c, bk in pending if is_bk_shape(bk)]
        # 本批采集：未覆盖的前 max_boards 个
        batch = pending[:max_boards]
        total_members = 0
        n_fail = 0          # 传输类失败（重试满 / 熔断快速失败）的板块数 —— 归因分叉用
        first_err = ""      # **首个**失败 = 根因；不取最后一个：熔断后的快速失败会覆盖根因
        for b, code, bk in batch:
            # **写入码 = 拉取码 = `bk`（东财 BK 码）**：`concept_member.concept_code` 的列注释
            # （`models/concept.py:50`）与 `concept_board` 是**同一码空间** —— 两表要
            # `/concept/boards → /concept/members` join 得上，写入端就**只许落 BK**。
            # 🔴 2026-09-28 15:00 起这一行写的是 `code`（同花顺源下的 `T+md5` 合成码）⇒
            #    两表错位、跨日 join 与板块口径进化静默 0 行（2026-09-29 回改，见派单 §问题①）。
            # 注意：`code` 仍留在日志里只作**追溯**（同一板块在 ths 源下的合成码），不再是入库键。
            #
            # 2026-09-29：成员链现在**会抛**传输异常（重试/熔断生效）⇒ 这里必须兜住它，
            # 否则一个板块失败就把整批告警面（及后续板块）一起打断。
            # 2026-12-22 换源：**新浪优先**（稳定可达），无同名板块再回退东财（长期不可达）
            members = []
            src = "em"
            try:
                from app.services.concept_adapter import fetch_concept_members_sina

                alt = fetch_concept_members_sina(str(b.get("concept_name") or ""))
                if alt:
                    members = alt
                    src = "sina"
                    logger.info("概念板块 %s：新浪源 %d 只成分股", b.get("concept_name"), len(alt))
            except Exception as exc2:  # noqa: BLE001
                logger.warning("概念板块 %s 新浪源失败: %s", b.get("concept_name"), exc2)
            if not members:
                try:
                    members = fetch_concept_members(bk)
                    src = "em"
                except Exception as exc:  # noqa: BLE001  传输类/熔断：本板块放弃，继续下一块并计失败
                    n_fail += 1
                    if not first_err:   # 只记首个：熔断后的快速失败文本（CircuitOpenError）不是根因
                        first_err = "%s: %s" % (type(exc).__name__, exc)
                    logger.error("概念板块 %s(拉取码 %s) 成分股请求最终失败(%d/%d): %s",
                                 b.get("concept_name"), bk, n_fail, len(batch), exc)
                    members = []
            inserted = 0
            for m in members:
                symbol = m.get("symbol")
                if not symbol or not symbol.isdigit():
                    continue
                if _exists(db, ConceptMember, concept_code=bk, symbol=symbol, trade_date=today):
                    continue
                db.add(ConceptMember(
                    concept_code=bk,
                    concept_name=b.get("concept_name", ""),
                    symbol=symbol,
                    name=m.get("name", ""),
                    trade_date=today,
                    pct_chg=m.get("pct_chg"),
                    source=src,
                ))
                inserted += 1
                total_members += 1
            db.commit()
            # 板块间节流（防封）：每采一块 sleep 一点
            time.sleep(0.8)
            logger.info("概念板块 %s(列表码 %s → 写入码 %s) 成分股入库 %d",
                        b.get("concept_name"), code, bk, inserted)
        logger.info("概念成分股增量入库: 本批 %d 板块/%d 成员, 已覆盖 %d/%d, 剩余 %d",
                    len(batch), total_members, len(covered_codes), len(boards), len(pending))
        # 🔴 静默本体（派单 `20260925-2300` §一.2）：**有可采板块却 0 成员入库** ⇒ ERROR ＋ 推送。
        # 为何不等 N 批（N 取 1 的理由）：这句话的两种成因 —— 码空间错 / 接口改版 —— **都不会自愈**，
        # 等 N 批只是把静默期再拉长（本事故已静默 3 个交易日）；且「本批非空」已排除了
        # 「全部已采完」这一合法空集 ⇒ 此处 0 命中必是故障，不存在假红。
        # 2026-09-29：**归因分叉**（`_stall_shape`）—— 判据非假阳，但文案必须指对方向。
        if batch and total_members == 0:
            shape, reason = _stall_shape(n_fail, len(batch), first_err)
            _alarm_member_stall(shape, reason, len(batch), len(boards), today)
        elif not boards:
            # 形态丙（2026-09-29 补 · 治 09-28 15:30 的静默）：**板块列表源链全挂 ⇒ 0 个板块**时
            # 甲判据（`batch` 空）与乙判据（`len(unresolvable) == len(boards)` ⇒ 0 == 0 不成立）
            # **都不成立** ⇒ 整链停摆却零告警。实测 09-28 15:30 全网断连、`total=0`、无任何告警。
            _alarm_member_stall(
                "板块列表源链全挂",
                "板块列表源链全挂（0 个板块：同花顺/新浪/东财三源全空）",
                0, 0, today,
            )
        elif len(unresolvable) == len(boards):
            # 形态乙：源桥不可用（东财列表拉不到）⇒ 全量板块一个都映射不到 BK 码。
            # 这是本次静默停摆（09-23/24/25）的真实形态，**必须能红**，否则又会静默。
            _alarm_member_stall("码桥不可用", "全部板块码无法映射到东财 BK 码（源桥不可用）",
                                0, len(boards), today)
        if unresolvable and len(unresolvable) < len(boards):
            # 部分不可解析才走 WARNING（全量不可解析已在上面的分支 ERROR ＋ 推送，不重复报）
            logger.warning(
                "概念成分股: %d/%d 个板块码无法映射到东财 BK 码（源=%s）⇒ 本日不可采，未计入待采",
                len(unresolvable), len(boards),
                ",".join(sorted({str(b.get("source") or "?") for b in unresolvable})),
            )
        return {
            "boards": len(batch), "members": total_members,
            "covered": len(covered_codes), "total": len(boards),
            "remaining": len(pending), "unresolvable": len(unresolvable),
            # 跨源桥完整性（2026-09-29 新增字段，既有字段逐字节不变）：
            # `bridge_complete=False` ⇒ 桥被截断，本批的「可采」窗口本身就是残缺的，
            # 消费方不该把它当全量口径用。
            "bridge_complete": bridge_complete, "bridge_count": bridge_count,
        }
    finally:
        db.close()


def run_concept_refresh() -> dict:
    """定时入口：采集概念板块列表 + 一批未覆盖板块成分股（增量分批，防封）。"""
    board_res = update_concept_boards()
    member_res = update_concept_members(max_boards=20)
    return {"boards": board_res, "members": member_res}
