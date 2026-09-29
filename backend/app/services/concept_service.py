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
COVERAGE_ABS_FLOOR_BOARD = 200
COVERAGE_ABS_FLOOR_DAILY = 300


def coverage_alarm(prev_n: int, today_n: int, ratio: float = COVERAGE_MIN_RATIO,
                   floor: int = 0) -> str | None:
    """纯判据：当日覆盖越线 ⇒ 返回告警文本；否则 `None`。

    **两条线并存、谁先命中报谁**：
    ① **绝对下限**（`floor > 0` 时）：`today_n < floor` 即报 —— **不看基线**，
       故基线缺失（`prev_n <= 0`）时仍然有效；
    ② **比值**：`today_n < prev_n × ratio` 才报；`prev_n <= 0`（库空/首次采集）不出判
       —— 无基线时比值报警恒为假红。

    约定：比较用严格 `<`；本函数不碰 IO，便于「造输入断言报警 / 改坏判据断言不报」的双向对照。
    """
    if floor > 0 and today_n < floor:
        return ("当日 %d 个 < 绝对下限 %d 个（与基线无关），缺口 %d 个"
                % (today_n, floor, floor - today_n))
    if prev_n <= 0:
        return None
    if today_n < prev_n * ratio:
        return ("当日 %d 个 < 前一交易日 %d 个 × %.2f = %.0f 个，缺口 %d 个（覆盖率 %.1f%%）"
                % (today_n, prev_n, ratio, prev_n * ratio,
                   prev_n - today_n, 100.0 * today_n / prev_n))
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
                         floor: int = 0) -> str | None:
    """覆盖不足 ⇒ 打 `ERROR` ＋ 推送（不是一行 `WARNING`）；返回告警文本供回执引用。

    与 `v1.8.72①`（任务时点 vs 数据源就绪刻）同族的现场判据：不区分「换源」与「采集中断」
    就会反复误判，故告警文本**必带两日各自的源标签**，源不同时额外点明。

    `floor` = 绝对下限（见 `coverage_alarm`），与比值判据**并存**。
    """
    prev_date, prev_n, prev_src = _prev_day_coverage(db, model, today)
    msg = coverage_alarm(prev_n, today_n, floor=floor)
    if not msg:
        return None
    tip = ""
    if prev_src and src_today and prev_src != src_today:
        tip = "；⚠ 源已切换（%s → %s）⇒ 请先区分「换源」与「采集中断」" % (prev_src, src_today)
    logger.error(
        "🔴 %s覆盖不足（部分缺失）: %s；对比日=%s（源=%s）· 当日源=%s%s",
        label, msg, prev_date, prev_src or "?", src_today or "?", tip,
    )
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


def update_concept_boards() -> dict:
    """采集东财概念板块列表并入库。返回 {boards}。

    修复（2026-08-28）：同日二次刷新时走"更新"分支——此前把 _exists(布尔) 当 ORM 行用，
    当天已有板块行(如手动刷新/早间采集)时 exist=True → True.concept_name 报 AttributeError。
    改为直接查询 ORM 行。
    """
    boards = _dedupe_boards(fetch_concept_boards())
    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        inserted = updated = 0
        for b in boards:
            if not b.get("concept_code"):
                continue
            exist = (
                db.query(ConceptBoard)
                .filter(
                    ConceptBoard.concept_code == b["concept_code"],
                    ConceptBoard.trade_date == today,
                )
                .first()
            )
            data = {
                "concept_code": b["concept_code"],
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
        logger.info("概念板块入库: 新增 %d, 更新 %d", inserted, updated)
        # 「部分缺失」显式告警（DSH `20260925-2240` §三.3）：**取库内当日实数**，
        # 不取本次拉取条数 —— 用户看到的是库里的覆盖，二次刷新可能只补一部分。
        n_today = db.execute(
            select(func.count(func.distinct(ConceptBoard.concept_code)))
            .where(ConceptBoard.trade_date == today)
        ).scalar() or 0
        src_today = next((b.get("source", "") for b in boards if b.get("source")), "")
        if coverage_check_applicable(today):
            warn_if_undercovered(db, ConceptBoard, today, int(n_today), src_today,
                                 floor=COVERAGE_ABS_FLOOR_BOARD)
        else:
            logger.info("非交易日（%s），跳过概念板块覆盖判据", today)
        return {"boards": len(boards), "inserted": inserted, "updated": updated,
                "covered": int(n_today)}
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
    try:  # 懒导入：jobs 在函数级反向依赖本模块，模块级导入会成环（同 warn_if_undercovered）
        from app.collectors.jobs import _notify_agent

        _notify_agent(
            "概念成分股链停摆[%s]" % shape,
            "%s\n本批可采 %d 个 / 全量 %d 个 · 归属日 %s · 库=%s"
            % (reason, n_batch, n_boards, today, "stock_tool.db"),
        )
    except Exception as exc:  # noqa: BLE001  推送失败不能反过来压掉 ERROR 日志
        logger.warning("概念成分股停摆告警推送失败: %s", exc)


# ── 码空间守卫（2026-09-29 立据 · 写入端只落东财 BK 码）─────────────────────────
# 立据：`concept_member.concept_code` 的列注释（`models/concept.py:50`）与 `concept_board`
# 都是「东财 BK 码」，两表要 `/concept/boards → /concept/members` join 得上；而 09-28 15:00
# 起这一列被写成**板块列表自身码**（ths/sina 的 `T+md5(名)[:8]`）⇒ 两表错位、跨日消费静默
# 0 行（1292 行 / 23 码）。写入端已回改成 `bk`；本守卫再把「落库的键必须是 `^BK\d+$`」
# 变成**每次采集都自证的断言** —— 09-28 能悄悄累积 1292 行，就是因为全链没有一步检查形状。
BK_CODE_SHAPE = r"^BK\d+$"          # `concept_member.concept_code` 的唯一合法形状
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
            try:
                members = fetch_concept_members(bk)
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
                    source="em",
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
