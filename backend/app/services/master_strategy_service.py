"""策略自我进化中枢：所有选股策略按天/环境/板块汇总 → 胜率验证 → 终极策略 → 下发权重 → 循环迭代。

闭环管线（run_evolution_round 每日收盘后执行）：
1. 汇总：读 strategy_evolution 已回填记录，按 环境×板块×策略 分组
2. 验证：统计每组 1/3/5 日胜率/达标率/平均收益
3. 提炼：写入 master_strategy（终极策略中枢），标 强化/稳定/观察/淘汰
4. 下发：更新 strategy_skill_weight（各选股功能实际读取的权重）
5. 迭代：写 evolution_round 快照（技能分布/权重调整/本轮结论）

板块维度：industry 类策略的 factors JSON 含 industry 字段；其他策略归"全部"，
额外按个股所属行业（StockBoard）扩展板块维度。
"""
import datetime as dt
import json

from sqlalchemy import func, select, text

from app.core.database import SessionLocal
from app.core.logging import get_logger

logger = get_logger("master_evol", "calc")

MIN_SAMPLES = 10  # 提炼最小样本
HIT_3D_THRESHOLD = 3.0  # 达标：3日≥3%

# 独立战法（2026-08-28 用户定位）：微龙战法/A杀反抽 是"独立战法"——基于原始提示词主逻辑的
# 固定规则战法，不是"正常"选股策略；**不参与终极进化**：
# 不进 master_strategy 提炼、不下发 strategy_skill_weight 权重、不列入终极策略建议，
# 权重恒为 1.0（中性）。与早盘宝/尾盘宝"独立功能"的区别：后者有自身维度独立进化
# (morning_dim/tail 板块)，前者完全独立（战法逻辑由提示词定义，进化不干预）。
INDEPENDENT_TACTICS = {"microdragon", "rebound"}

# 独立功能（2026-08-28 用户定位）：早盘宝/尾盘宝 是"独立功能"——依托自身竞价/盘面数据挑股。
# 与独立战法不同，它们**有自身维度/板块的独立进化**（morning_dim 能力维度、tail 板块级权重）；
# 但其**整体层**（board='全部' 的汇总权重）不参与终极进化的淘汰判定——展示为"独立/1.0"，
# 避免 master 用通用池短期胜率对整体误判"淘汰"污染终极策略建议/仪表盘（选股侧本就 allow_elimination=False）。
INDEPENDENT_FUNCTIONS = {"morning", "tail"}
# 注意：淘汰不放进 STATUS_RULES——(0,0) 下限恒真会让任何样本≥10 的策略优先命中淘汰，
# 单日极端行情（10 只全亏）就会误杀整策略。淘汰由 _status_for 单独判断（需 n≥20 且胜率<40%）。
STATUS_RULES = [
    ("强化", 55.0, 40.0, 1.3),
    ("稳定", 45.0, 0.0, 1.0),
]  # 绝对轨（口径不变，保留向后兼容）：(状态, 3日胜率下限, 达标率下限, 权重)
# ---- DSH 派单 20260910-2338 改动一（2026-09-11 CB-Worker 实施）：绝对阈值 → 相对分位 + 绝对底线双轨 ----
# 动机：12 轮进化「强化」恒为 0——绝对门槛 wr3≥55 在震荡市不可达（全队 wr3 37.2%），权重梯度形同虚设。
# 双轨 = ①相对轨（本轮候选池内胜率分位，入口随市场水位自适应）②绝对轨（上表，满足即升，保证不退化）。
# 绝对底线（win3 下限）保留，防「矮子里拔将军」：分位再高，胜率不到底线也不升级。
#
# ⚠️ 底线取值偏离派单示例（示例写「前5%且≥50%」），理由（12 轮回放实测，非拍脑袋）：
#    分组粒度候选池（33 组）胜率区间 21.2%~48.3%，池内最高仅 48.3% —— 照抄 ≥50 底线，
#    强化在 12 轮里仍然恒为 0（回放实测 NEW_STRONG_12R=0），等于没改。
#    故底线改为复用「现有代码里已有的两条线」，不新造数字：
#      · 强化底线 45.0 = 原「稳定」绝对线（上表 STATUS_RULES[1][1]）→ 强化不得低于原稳定线
#      · 稳定底线 40.0 = 现「淘汰」线（_status_for 中 win3 < 40 判淘汰）→ 稳定 = 淘汰区的补集
#    这样既让梯度真正活起来（回放：12 轮出现多次状态迁移、强化不再恒 0），又不放行任何低于淘汰线的组。
#    12 轮回放校准证据见 00-Inbox/Pending-Review/2026-09-11-scoreboard-winrate-calibration-cbworker.md
REL_RULES = [
    ("强化", 0.95, 45.0, 1.3),
    ("稳定", 0.80, 40.0, 1.0),
]  # (状态, 本轮胜率分位下限, 胜率绝对底线, 权重)
STATUS_OBSERVE = ("观察", 0.8)
# 淘汰判定最小样本：≥2 天样本（20 条）且胜率<40% 才淘汰，防止单日误杀
ELIMINATE_MIN_SAMPLES = 20

STRATEGY_CN = {
    "morning": "早盘宝", "tail": "尾盘宝", "industry": "行业精选",
    "microdragon": "微龙战法", "build_candidate": "建仓候选",
    "screener_breakout": "强势突破", "screener_pullback": "回踩低吸",
    "screener_bottom_reversal": "底部反转", "screener_trend_follow": "趋势跟随",
    "screener_oversold_bounce": "超跌反弹",
    "watch_trend_breakout": "关注·突破", "watch_trend_pullback": "关注·低吸",
    "watch_trend_follow": "关注·趋势", "watch_reversal_bottom": "关注·底部",
    "watch_reversal_oversold": "关注·超跌", "watch_momentum_limit": "关注·涨停",
    "watch_momentum_strong": "关注·放量",
}


def _strategy_cn(stype: str) -> str:
    return STRATEGY_CN.get(stype, stype)


def _horizon_label(stype: str) -> str:
    """策略周期标签（短线/波段/长线），供展示区分不同炒股类型。"""
    try:
        from app.services.contracts.trading_contracts import HORIZON_META, horizon_of  # P1-c

        return HORIZON_META[horizon_of(stype)]["label"]
    except Exception:  # noqa: BLE001
        return ""


# 淘汰判定最小样本：单日 10 条样本（如某策略当日 10 只遇极端行情全亏）不足以判定"策略差"，
# 误淘汰会把策略权重降到 0.3 导致后续选股被整体剔除（样本越少越难翻身）。
# 淘汰需 ≥2 天样本（20 条）且胜率 <40%；样本不足一律观察（宁缺毋滥）。
ELIMINATE_MIN_SAMPLES = 20


def _pct_rank(sorted_vals: list, v: float) -> float | None:
    """中位秩分位：v 在已升序排列的候选池中的分位（0~1）。空池返回 None。

    同值取中位秩（bisect_left/right 均值），避免并列值时名次抖动。
    """
    if not sorted_vals:
        return None
    import bisect

    lo = bisect.bisect_left(sorted_vals, v)
    hi = bisect.bisect_right(sorted_vals, v)
    return (lo + 0.5 * (hi - lo)) / len(sorted_vals)


def _market_win_3d(db) -> float | None:
    """全局市场 3 日胜率（**最近 120 个交易日**全市场 LEAD(close,3) 平均上涨占比，%）。

    用途：作为「相对市场基准」的 lift 参照（证伪脚本 `_dsh_tmp/recon/dsh_metric_falsify.py` 同口径）。
    2026-10-13 亲验：近期熊市基准 ≈42%，策略 44.8% ⇒ lift 仅 +2.7pp ⇒
    55% 绝对门在熊市是不可达的（要求 +13pp alpha）。
    口径：**最近 120 交易日**（≈半年，反映当前市场水位）—— 不用全周期（含牛市会拉到 ≈47.5%，
    让熊市策略的 lift 系统性偏负、误导「跑输市场」）。
    **只读透出、不接任何门**：判档换门需先回测校准 margin（见 v3 §8），本函数不改变 status/weight。
    """
    try:
        row = db.execute(text(
            "SELECT AVG(CASE WHEN fut3d>0 THEN 1.0 ELSE 0.0 END)*100 "
            "FROM (SELECT ts_code, "
            "  (EXP(SUM(LOG(1+COALESCE(pct_chg,0)/100.0)) OVER "
            "     (PARTITION BY ts_code ORDER BY trade_date "
            "      ROWS BETWEEN 1 FOLLOWING AND 3 FOLLOWING)) - 1)*100 AS fut3d "
            "  FROM kline_daily "
            "  WHERE trade_date >= (SELECT MIN(d) FROM "
            "    (SELECT DISTINCT trade_date AS d FROM kline_daily ORDER BY d DESC LIMIT 120)))"
        )).fetchone()
        return round(float(row[0]), 1) if row and row[0] is not None else None
    except Exception as exc:  # noqa: BLE001 —— 拿不到基准只是「无法透出」，绝不阻断判档
        logger.warning("市场基准 3 日胜率取数失败（只读透出，不接门）：%s", exc)
        return None


def _status_for(win3: float, hit3: float, n: int, pct: float | None = None) -> tuple[str, float]:
    """按胜率/达标率/样本定状态与权重（宁缺毋滥：样本不足一律观察）。

    pct = 本轮候选池内本组胜率的相对分位（相对轨）；None 时只用绝对轨（向后兼容）。
    判定顺序：相对轨 → 绝对轨 → 淘汰 → 观察。
    相对轨必须排在绝对轨之前：否则 wr≥45 的组会被绝对轨先判成「稳定」而永远够不到「强化」，
    相对轨就只剩收紧作用、失去抬升能力（改动一的初衷正是让强化可达）。
    """
    if n < MIN_SAMPLES:
        return STATUS_OBSERVE
    # ① 相对轨（改动一新增）：分位达标 且 胜率不低于绝对底线（防矮子里拔将军）
    if pct is not None:
        for status, q_min, wr_floor, weight in REL_RULES:
            if pct >= q_min and win3 >= wr_floor:
                return status, weight
    # ② 绝对轨（口径不变，保底不退化）
    for status, wr_min, hr_min, weight in STATUS_RULES:
        if win3 >= wr_min and hit3 >= hr_min:
            return status, weight
    if win3 < 40.0 and n >= ELIMINATE_MIN_SAMPLES:
        return "淘汰", 0.3
    return STATUS_OBSERVE


# ---- DSH 派单 20260911-1600 改动二（2026-09-11 CB-Worker 实施）：相对轨候选池「分池归一」----
# 问题：相对轨原先只用一个「全局候选池」打分位，早盘宝能力维度(morning_dim:*)、尾盘宝维度
#      (tail_dim:*)、行业精选(industry)、选股器策略全部同池比名次 —— 口径不可比：
#      · 维度是「能力切片」，同一批个股被拆进多个维度，入场/出场节奏与整段策略不同；
#      · 各窗口胜率分布不同（short 用 pct_1d，mid 用 pct_5d），同池排名会串味；
#      · 实测（12 轮回放）同一单池内 牛 组中位胜率 38.2% vs 震荡 45.0%（差 6.8pp），
#        即同一分位在牛/震荡两态下含义不同 → 分位阈值不可跨态解释。
# 方案（最小改动、可回退）：按「族」分池打分位；族池过小则按「评估窗口」并入同级桶；
#      桶仍不足则退回全局池（= 现状口径，安全兜底，不制造新口径）。
# ⚠️ 回放实测（脚本 backend/scripts/cbw_relpool_replay.py，同数据/同分组/同阈值）：
#      迁移 55→54 次、morning_dim 45→44 次、池内胜率极差 27.1%→25.0% —— **收益极小**。
#      归因：55 次迁移里 50 次是「样本变动」、仅 5 次是「池成员变动」，即抖动主因是
#      小组样本噪声（n≈10~20），不是池口径。本改动只修「跨族串味」这个结构问题，
#      不解决（也不该假装解决）抖动 —— 真正动抖动需改评分口径（收缩/滞回），已报 DSH 拍板。
POOL_MIN_GROUPS = 10  # 候选池最小组数：N 组最高分位 =(N-0.5)/N，令 ≥0.95 可达需 N≥10


def _pool_of(board: str, stype: str) -> str:
    """相对轨候选池族：能力维度 / 行业精选 / 策略 各自成池（同族 = 同质可比口径）。"""
    if board.startswith("morning_dim:"):
        return "morning_dim"
    if board.startswith("tail_dim:"):
        return "tail_dim"
    if stype == "industry":
        return "industry"
    return "strategy"


def _pool_horizon(stype: str) -> str:
    """族的合并桶键（按评估窗口）：小池按窗口合并，保证桶内同为一种胜率口径。"""
    from app.services.contracts.trading_contracts import horizon_of  # P1-c

    base = stype
    if stype.startswith("morning_dim:"):
        base = "morning"
    elif stype.startswith("tail_dim:"):
        base = "tail"
    return f"win_{horizon_of(base)}"


def _pool_names(keys: list) -> dict:
    """候选组键列表 → {组键: 有效池名}。族池 ≥POOL_MIN_GROUPS 用族池本身；
    否则并入同评估窗口桶；桶仍不足则并入 'global'（现状口径兜底）。"""
    fam_size: dict[str, int] = {}
    for _env, board, stype in keys:
        fam = _pool_of(board, stype)
        fam_size[fam] = fam_size.get(fam, 0) + 1
    small = {f for f, c in fam_size.items() if c < POOL_MIN_GROUPS}
    win_size: dict[str, int] = {}
    for _env, board, stype in keys:
        if _pool_of(board, stype) in small:
            w = _pool_horizon(stype)
            win_size[w] = win_size.get(w, 0) + 1
    out = {}
    for key in keys:
        _env, board, stype = key
        fam = _pool_of(board, stype)
        if fam not in small:
            out[key] = fam
        else:
            w = _pool_horizon(stype)
            out[key] = w if win_size.get(w, 0) >= POOL_MIN_GROUPS else "global"
    return out


def _pool_pct(pools: dict, name: str, wr: float) -> float | None:
    """取池 name 内 wr 的分位；池不存在时回退 global 池。"""
    pool = pools.get(name) or pools.get("global") or []
    return _pct_rank(pool, wr)


def _board_of(db, ts_code: str) -> str:
    """个股所属行业（StockBoard 映射，无则"未分类"）。

    StockBoard 表字段为 symbol(6位代码)/board，须剥离 ts_code 的交易所后缀
    （600519.SH → 600519）再匹配。
    """
    try:
        from app.models.board import StockBoard

        symbol = (ts_code or "").split(".")[0]
        if not symbol:
            return "未分类"
        row = db.execute(
            select(StockBoard.board).where(StockBoard.symbol == symbol).limit(1)
        ).scalar_one_or_none()
        return row or "未分类"
    except Exception:  # noqa: BLE001
        return "未分类"


def _neutralize_frozen_weights(db, frozen: dict[str, str]) -> int:
    """把冻结策略在 `strategy_skill_weight` 的下发权重强制为中性 1.0（走无进化加成的裸策略）。

    DSH 2026-09-16 16:50 派单① 裁定甲案（冻结）的**下发面**半边：
    - **只改下发面** —— 不动 `strategy_evolution` / `evolution_skill` 一行（裁定「零数据变更」）。
    - **不置 0、不删行** —— 中性 = 1.0（选股侧 `get_strategy_weight` 读到的即"无加成"）。
    - `status` 置 `"冻结"` 作**可审计标记**（不加表列，复用既有列）。
    - 幂等：已是 1.0 的行只刷标记与时间戳，数值不变；解冻后由正常下发流程自然覆盖回真实权重。

    返回处理的行数。
    """
    from app.models.master_strategy import StrategySkillWeight

    now_s = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    touched = 0
    for st, why in frozen.items():
        rows = db.execute(
            select(StrategySkillWeight).where(StrategySkillWeight.strategy_type == st)
        ).scalars().all()
        for r in rows:
            if r.weight != 1.0:
                logger.info("估值口径冻结·下发权重中性化：%s|%s %s → 1.0（%s）",
                            r.environment, r.board, r.weight, why)
            r.weight = 1.0
            r.status = "冻结"
            r.last_updated = now_s
            touched += 1
    return touched


def run_evolution_round() -> dict:
    """执行一轮完整进化（每日收盘后调用）：汇总→验证→提炼→下发→记录。"""
    from app.models.evolution import StrategyEvolution
    from app.models.master_strategy import EvolutionRound, MasterStrategy, StrategySkillWeight

    today = dt.date.today().isoformat()
    db = SessionLocal()
    try:
        # 1. 读已回填记录
        rows = db.execute(
            select(StrategyEvolution).where(StrategyEvolution.pct_3d.isnot(None))
        ).scalars().all()
        if not rows:
            logger.info("策略进化中枢：暂无已回填样本（数据积累中）")
            return {"round": 0, "records": 0, "skills": 0, "note": "样本积累中"}

        # 1b. 估值口径污染隔离闸（DSH 09-16 裁定 · 与 evolution_service 同一真源，禁抄副本）
        #     冻结策略的样本整组剔出 ⇒ 既不上 master_strategy、也不进下发面的胜率统计。
        #     ⚠️ 只剔除**不够**：既有 strategy_skill_weight 行的旧权重仍在选股侧生效（实测
        #        牛·value_pick 提炼面 w=1.0 而下发面 w=1.3，两条管道已分叉）⇒ 必须同批把
        #        冻结策略的下发权重显式中性化为 1.0，否则「走无进化加成的裸策略」落空。
        from app.services.evolution_service import contamination_gate

        _frozen: dict[str, str] = {}
        _by_type: dict[str, list] = {}
        for _r in rows:
            _by_type.setdefault(_r.strategy_type, []).append(_r)
        _kept: list = []
        for _st, _sub in _by_type.items():
            _c, _d = contamination_gate(_st, _sub)
            if _d["frozen"]:
                _frozen[_st] = _d["reason"]
            else:
                _kept.extend(_c)
        rows = _kept
        if _frozen:
            logger.info("估值口径冻结：%s → 下发权重强制中性 1.0",
                        json.dumps(_frozen, ensure_ascii=False))
            _neutralize_frozen_weights(db, _frozen)
        if not rows:
            db.commit()  # 冻结中性化必须落盘，否则裸策略不生效（无样本轮次也要保住）
            logger.info("策略进化中枢：剔除冻结样本后暂无可用样本")
            return {"round": 0, "records": 0, "skills": 0, "note": "样本积累中"}

        # 2. 分组：环境×板块×策略
        #    - industry：以 factors.industry 为板块
        #    - morning：按"竞价能力维度"拆分独立进化（功能属性，如 量比抢筹/高开1-5%/主力流入），
        #      一条记录命中多个能力维度则各计一份；无命中归"全部"维度
        #    - 其他策略：以个股所属行业 board 为板块
        groups: dict[tuple[str, str, str], list] = {}
        for r in rows:
            env = r.environment or "全部"
            if r.strategy_type == "industry":
                try:
                    board = json.loads(r.factors or "{}").get("industry", "全部")
                except Exception:  # noqa: BLE001
                    board = "全部"
                key = (env, board, r.strategy_type)
                groups.setdefault(key, []).append(r)
            elif r.strategy_type == "morning":
                dims = {}
                try:
                    dims = json.loads(r.factors or "{}").get("morning_dims", {})
                except Exception:  # noqa: BLE001
                    dims = {}
                if dims:
                    for dim in dims:
                        key = (env, f"morning_dim:{dim}", r.strategy_type)
                        groups.setdefault(key, []).append(r)
                else:
                    groups.setdefault((env, "全部", r.strategy_type), []).append(r)
            elif r.strategy_type == "tail":
                # 尾盘宝能力维度独立进化（D6①，2026-08-29，仿 morning_dim）：
                # 按命中能力维度拆分（一条记录命中多维度各计一份），无命中归"全部"
                dims = {}
                try:
                    dims = json.loads(r.factors or "{}").get("tail_dims", {})
                except Exception:  # noqa: BLE001
                    dims = {}
                if dims:
                    for dim in dims:
                        key = (env, f"tail_dim:{dim}", r.strategy_type)
                        groups.setdefault(key, []).append(r)
                else:
                    groups.setdefault((env, "全部", r.strategy_type), []).append(r)
            else:
                board = _board_of(db, r.ts_code) or "全部"
                key = (env, board, r.strategy_type)
                groups.setdefault(key, []).append(r)

        # 3. 提炼终极策略（master_strategy）
        # ---- 改动一（相对轨）预扫描：本轮候选池的胜率分布，供 _pct_rank 打分位 ----
        # 口径与主循环完全一致（同一 eval_window / 同一 MIN_SAMPLES 门槛），保证分位可比。
        # 先扫描后判定 = 两趟，不改主循环写入逻辑（低风险）。
        _wr_pool: list = []
        _wr_by_key: dict = {}
        for (_p_env, _p_board, _p_stype), _p_items in groups.items():
            if _p_stype in INDEPENDENT_TACTICS:
                continue
            from app.services.contracts.trading_contracts import eval_window as _p_ew  # P1-c

            _p_meta = _p_ew(_p_stype)
            _p_fld = _p_meta["eval_field"]
            _p_ie = [x for x in _p_items if getattr(x, _p_fld, None) is not None]
            if len(_p_ie) < MIN_SAMPLES:
                continue
            _wr = round(sum(1 for x in _p_ie if (getattr(x, _p_fld, None) or 0) > 0) / len(_p_ie) * 100, 1)
            _wr_pool.append(_wr)
            _wr_by_key[(_p_env, _p_board, _p_stype)] = _wr
        _wr_pool.sort()
        # 改动二（分池归一）：把候选组按族分池（小池按窗口合并，再兜底全局池）
        _name_of = _pool_names(list(_wr_by_key.keys()))
        _pools: dict[str, list] = {}
        for _k, _wr in _wr_by_key.items():
            _pools.setdefault(_name_of[_k], []).append(_wr)
        for _p in _pools.values():
            _p.sort()
        # global 显式 = 全量候选池（= 改动二之前的现状口径，兜底不制造新口径）；
        # 若用 setdefault，会被 _pool_names 里"池太小→global"的桶覆盖成子集，口径就不是现状了。
        _pools["global"] = list(_wr_pool)
        logger.info("改动一·相对分位轨候选池：%d 组，胜率区间 %s~%s；"
                    "改动二·分池：%s（池最小组数门槛 %d）", len(_wr_pool),
                    _wr_pool[0] if _wr_pool else "—", _wr_pool[-1] if _wr_pool else "—",
                    {k: len(v) for k, v in sorted(_pools.items())}, POOL_MIN_GROUPS)

        now_s = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        skill_stats = {"强化": 0, "稳定": 0, "观察": 0, "淘汰": 0}
        strategy_summary: dict[str, dict] = {}
        weight_changes: dict[str, dict] = {}
        # ① 相对市场基准 lift（只读透出，2026-10-13）：算一次市场 3 日基准胜率，供每组 advice 展示 lift
        _mkt_win = _market_win_3d(db)

        for (env, board, stype), items in groups.items():
            # 独立战法（微龙/A杀反抽）：不参与终极进化提炼（提示词定义战法，进化不干预）
            if stype in INDEPENDENT_TACTICS:
                continue
            # 周期匹配评估：短线用 1/3 日，波段/长线用 5 日（策略周期 vs 评估窗口对应）
            from app.services.contracts.trading_contracts import eval_window  # P1-c

            win_meta = eval_window(stype)
            eval_field = win_meta["eval_field"]
            hit_field = win_meta["hit_field"]
            hit_thr = win_meta["hit_threshold"]
            horizon_label = win_meta["label"]

            # 仅用评估窗口字段已回填的记录（如 5 日胜率需 5 日后数据；未回填不产生假 0 胜率）
            items_e = [x for x in items if getattr(x, eval_field, None) is not None]
            n = len(items_e)
            if n == 0:
                continue  # 该周期数据未积累，保持原状态（不更新）

            wins1 = sum(1 for x in items_e if (x.pct_1d or 0) > 0)
            wins_e = sum(1 for x in items_e if (getattr(x, eval_field, None) or 0) > 0)
            # 🔴 2026-09-14 DSH 裁定（收件巡检 ⑱「hits_e 分母与 hit_field 不同源」）：
            #   原版 **分母 n 来自 eval_field 的行数、分子却数 hit_field ≥ 阈值** ⇒ 当两个窗口不同源时
            #   （如 short 线 eval=pct_1d / hit=pct_3d），**hit_field 尚未回填的行被当成"未达标"** ⇒ 系统性低估。
            #   实测（morning）：现码 22.5% vs 真值 27.0%（低估 4.5pp）。现改为**分子分母同源**：
            #   只用 hit_field 已回填的行做达标率（未回填 = 不可测，既不进分子也不进分母）。
            items_h = [x for x in items if getattr(x, hit_field, None) is not None]
            n_h = len(items_h)
            hits_e = sum(1 for x in items_h if (getattr(x, hit_field, None) or 0) >= hit_thr)
            avg3 = round(sum((x.pct_3d or 0) for x in items_e) / n, 2)
            avg_e = round(sum((getattr(x, eval_field, None) or 0) for x in items_e) / n, 2)
            wr1 = round(wins1 / n * 100, 1)
            wr_e = round(wins_e / n * 100, 1)
            hr_e = round(hits_e / n_h * 100, 1) if n_h else 0.0
            # 改动二：分池打分位（族池；小池按窗口合并；再兜底全局池）。组键不在候选池
            # 名单内（如样本不足）时回落 global，与改动前口径一致。
            _pname = _name_of.get((env, board, stype), "global")
            status, weight = _status_for(wr_e, hr_e, n, pct=_pool_pct(_pools, _pname, wr_e))
            if board == "全部" and stype in INDEPENDENT_FUNCTIONS:
                status, weight = "独立", 1.0  # 独立功能整体层标注（维度/板块层仍进化）
            skill_stats[status] = skill_stats.get(status, 0) + 1

            advice = (
                f"{env}市 · {board} · {_strategy_cn(stype)}（{horizon_label}）：样本{n}，"
                f"{eval_field[-3:]}胜率{wr_e}% / 达标率{hr_e}% / 均收益{avg_e:+.2f}%"
                + (f" / 市场基准{_mkt_win}% / lift{wr_e - _mkt_win:+.1f}pp" if _mkt_win is not None else "")
                + (f" → {status}（权重{weight}）" if n >= MIN_SAMPLES else " → 样本不足，观察")
            )
            exist = db.execute(
                select(MasterStrategy).where(
                    MasterStrategy.environment == env,
                    MasterStrategy.board == board,
                    MasterStrategy.strategy_type == stype,
                )
            ).scalar_one_or_none()
            if exist:
                exist.sample_count = n
                exist.win_rate_1d = wr1
                exist.win_rate_3d = wr_e
                exist.hit_rate_3d = hr_e
                exist.avg_3d = avg3
                exist.avg_5d = avg_e
                exist.status = status
                exist.weight = weight
                exist.advice = advice
                exist.last_updated = now_s
            else:
                db.add(
                    MasterStrategy(
                        environment=env, board=board, strategy_type=stype,
                        sample_count=n, win_rate_1d=wr1, win_rate_3d=wr_e,
                        hit_rate_3d=hr_e, avg_3d=avg3, avg_5d=avg_e,
                        status=status, weight=weight, advice=advice, last_updated=now_s,
                    )
                )
            # 按策略聚合摘要
            strategy_summary.setdefault(stype, {"n": 0, "wins": 0, "hits": 0, "n_h": 0, "avg3": 0.0})
            s = strategy_summary[stype]
            s["n"] += n
            s["wins"] += wins_e
            s["hits"] += hits_e
            s["n_h"] += n_h
            s["avg3"] += avg3 * n

        # 4. 下发权重（strategy_skill_weight：两级架构 2026-08-28，b18/b19）
        #    L2 总兜底：(env, '全部', stype) —— 跨板块汇总（原 (env,stype) 语义，board='全部'）
        #    L1 板块级：(env, board, stype) —— 板块内单独进化，样本 ≥ MIN_SAMPLES 才写（防碎样本噪声）
        #    morning 能力维度：strategy_type='morning_dim:xx'，board='全部'（保持原机制）
        round_no = (db.execute(select(func.max(EvolutionRound.round_no))).scalar() or 0) + 1

        def _upsert_weight(env: str, board: str, stype: str, items: list, min_samples: int = 0) -> None:
            """按 (env, board, stype) 计算胜率并 upsert 权重；样本 < min_samples 不写（走回退链）。"""
            from app.services.contracts.trading_contracts import eval_window  # P1-c

            eval_base = "morning" if stype.startswith("morning_dim:") else stype
            if stype.startswith("tail_dim:"):
                eval_base = "tail"  # 尾盘宝维度沿用 tail 的周期评估窗口（短线/波段，3日）
            win_meta = eval_window(eval_base)
            eval_field = win_meta["eval_field"]
            hit_field = win_meta["hit_field"]
            hit_thr = win_meta["hit_threshold"]
            items_e = [x for x in items if getattr(x, eval_field, None) is not None]
            n = len(items_e)
            if n == 0 or n < min_samples:
                return
            wins_e = sum(1 for x in items_e if (getattr(x, eval_field, None) or 0) > 0)
            # 2026-09-14 DSH 裁定 ⑱：达标率**分子分母同源**（用 hit_field 已回填的行），与主循环同口径
            items_h = [x for x in items if getattr(x, hit_field, None) is not None]
            n_h = len(items_h)
            hits_e = sum(1 for x in items_h if (getattr(x, hit_field, None) or 0) >= hit_thr)
            wr_e = round(wins_e / n * 100, 1)
            hr_e = round(hits_e / n_h * 100, 1) if n_h else 0.0
            # 改动二：与主循环同口径分池打分位（L1 板块级/L2 汇总级各自族池；不在名单回落 global）
            _pname = _name_of.get((env, board, stype), "global")
            status, weight = _status_for(wr_e, hr_e, n, pct=_pool_pct(_pools, _pname, wr_e))
            if board == "全部" and stype in INDEPENDENT_FUNCTIONS:
                # 独立功能（早盘宝/尾盘宝）整体层：展示"独立/1.0"，不参与终极进化淘汰判定；
                # 真实进化在其维度层(morning_dim)与板块层(tail board)进行。
                status, weight = "独立", 1.0
            exist = db.execute(
                select(StrategySkillWeight).where(
                    StrategySkillWeight.environment == env,
                    StrategySkillWeight.board == board,
                    StrategySkillWeight.strategy_type == stype,
                )
            ).scalar_one_or_none()
            if exist:
                old_w = exist.weight
                exist.weight = weight
                exist.status = status
                exist.sample_count = n
                exist.win_rate_3d = wr_e
                exist.updated_round = round_no
                exist.last_updated = now_s
                if old_w != weight:
                    weight_changes[f"{env}|{board}|{stype}"] = {"from": old_w, "to": weight, "status": status}
            else:
                db.add(
                    StrategySkillWeight(
                        environment=env, board=board, strategy_type=stype, weight=weight,
                        status=status, sample_count=n, win_rate_3d=wr_e,
                        updated_round=round_no, last_updated=now_s,
                    )
                )
                weight_changes[f"{env}|{board}|{stype}"] = {"from": 1.0, "to": weight, "status": status}

        # L2 总兜底：按 (env, stype) 跨板块汇总（board='全部'）
        l2: dict[tuple[str, str], list] = {}
        for (env, board, stype), items in groups.items():
            l2.setdefault((env, stype), []).extend(items)
        for (env, stype), items in l2.items():
            if stype in INDEPENDENT_TACTICS:
                continue  # 独立战法不参与终极进化下发
            _upsert_weight(env, "全部", stype, items, min_samples=0)

        # L1 板块级：真实板块（'全部' 与 morning_dim/tail_dim 维度组不在此层）
        for (env, board, stype), items in groups.items():
            if board == "全部" or board.startswith("morning_dim:") or board.startswith("tail_dim:") or stype in INDEPENDENT_TACTICS:
                continue
            _upsert_weight(env, board, stype, items, min_samples=MIN_SAMPLES)

        # 功能能力维度下发（morning_dim / tail_dim）：
        # 维度组在 groups 的 board 槽位（如 morning_dim:高开1-5% / tail_dim:价值潜伏），
        # 把维度权重写回 strategy_skill_weight（strategy_type=维度名, board='全部'），
        # 供选股侧 get_strategy_weight(..., 'morning_dim:xx'/'tail_dim:xx') 读取。
        # ⚠️ b19 重构(8-28 晚)曾丢失此环——morning_dim 权重自 8-28 20:36 起冻结不再更新；
        # 本次(8-29)恢复并新增 tail 维度（D6①）。维度样本 < MIN_SAMPLES 时 _status_for 判"观察"。
        for (env, board, stype), items in groups.items():
            if board.startswith("morning_dim:") or board.startswith("tail_dim:"):
                _upsert_weight(env, "全部", board, items, min_samples=0)

        # 清理独立战法的历史权重行（独立后不再有进化权重，残留行会误导展示）
        try:
            from sqlalchemy import delete as _delete

            db.execute(
                _delete(StrategySkillWeight).where(
                    StrategySkillWeight.strategy_type.in_(list(INDEPENDENT_TACTICS))
                )
            )
        except Exception:  # noqa: BLE001
            pass

        # 5. 记录本轮（evolution_round；幂等：同交易日已建轮次则更新，round_no = max+1 防并发冲突）
        filled = db.execute(
            select(func.count(StrategyEvolution.id)).where(StrategyEvolution.pct_3d.isnot(None))
        ).scalar()
        summary_out = {
            st: {
                "name": _strategy_cn(st),
                "n": v["n"],
                "win_rate_3d": round(v["wins"] / v["n"] * 100, 1) if v["n"] else 0,
                "hit_rate_3d": round(v["hits"] / v["n_h"] * 100, 1) if v["n_h"] else 0,
                "avg_3d": round(v["avg3"] / v["n"], 2) if v["n"] else 0,
            }
            for st, v in strategy_summary.items()
        }
        # 强化清单同步双轨口径（改动一）：绝对轨 ∪ 相对轨，避免 note 与实际 skill_stats 口径不一致
        # 改动二注：此处 v 是「按 strategy_type 跨 env/board 汇总」的聚合值（粒度 ≠ 单组），
        # 无对应族池可比 → 仍用全局池 _wr_pool 打分位（仅影响 note 文案，不参与状态/权重写入）。
        _strong_abs = [st for st, v in summary_out.items() if v["win_rate_3d"] >= 55 and v["hit_rate_3d"] >= 40]
        _strong_rel = [st for st, v in summary_out.items()
                       if v["n"] >= MIN_SAMPLES
                       and (_pct_rank(_wr_pool, v["win_rate_3d"]) or 0) >= REL_RULES[0][1]
                       and v["win_rate_3d"] >= REL_RULES[0][2]]
        strong = sorted(set(_strong_abs) | set(_strong_rel))
        note = (
            f"本轮 {today}：样本 {filled}，技能分布 {json.dumps(skill_stats, ensure_ascii=False)}"
            + (f"，强化策略：{', '.join(_strategy_cn(s) for s in strong)}" if strong else "，暂无强化策略")
            + ("，权重已下发下一轮选股" if weight_changes else "，权重无变化")
            + (f"，判据=绝对轨∪相对轨（本组池内前{REL_RULES[0][1]:.0%}且胜率≥{REL_RULES[0][2]:.0f}%，"
               f"候选池 {len(_wr_pool)} 组 / 分池 "
               f"{json.dumps({k: len(v) for k, v in sorted(_pools.items())}, ensure_ascii=False)}）")
        )
        # 幂等：同交易日已建轮次则更新（21:00 兜底与 20:05 主任务同日重跑不重复建）；
        # round_no 用 max+1 而非 count+1（删除过记录后 count 会复用编号，且并发下唯一约束冲突）
        exist_round = db.execute(
            select(EvolutionRound).where(EvolutionRound.trade_date == today)
        ).scalar_one_or_none()
        max_round = db.execute(select(func.max(EvolutionRound.round_no))).scalar() or 0
        round_no = exist_round.round_no if exist_round else (max_round + 1)
        round_fields = dict(
            environment="震荡",
            total_records=db.execute(select(func.count(StrategyEvolution.id))).scalar() or 0,
            filled_records=filled,
            skill_stats=json.dumps(skill_stats, ensure_ascii=False),
            strategy_summary=json.dumps(summary_out, ensure_ascii=False),
            weight_changes=json.dumps(weight_changes, ensure_ascii=False),
            note=note, created_at=now_s,
        )
        if exist_round:
            for k, v in round_fields.items():
                setattr(exist_round, k, v)
        else:
            db.add(EvolutionRound(round_no=round_no, trade_date=today, **round_fields))
        db.commit()
        logger.info("策略进化中枢：第 %d 轮完成（%s），%d 个技能，%d 个权重下发",
                    round_no, today, len(groups), len(weight_changes))
        return {
            "round": round_no, "records": filled, "skills": len(groups),
            "weight_changes": len(weight_changes), "note": note,
        }
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("策略进化中枢失败: %s", exc)
        return {"round": 0, "error": str(exc)}
    finally:
        db.close()


def get_master_dashboard() -> dict:
    """策略中枢仪表盘：终极策略 + 权重下发 + 进化轮次。"""
    from app.models.master_strategy import EvolutionRound, MasterStrategy, StrategySkillWeight

    db = SessionLocal()
    try:
        masters = db.execute(
            select(MasterStrategy).order_by(MasterStrategy.sample_count.desc()).limit(80)
        ).scalars().all()
        weights = db.execute(
            select(StrategySkillWeight).order_by(StrategySkillWeight.status.desc(), StrategySkillWeight.sample_count.desc())
        ).scalars().all()
        rounds = db.execute(
            select(EvolutionRound).order_by(EvolutionRound.round_no.desc()).limit(10)
        ).scalars().all()
        return {
            "master_strategies": [
                {
                    "environment": m.environment, "board": m.board,
                    "strategy_type": m.strategy_type,
                    "strategy_name": _strategy_cn(m.strategy_type),
                    "horizon": _horizon_label(m.strategy_type),  # 周期标签（短线/波段/长线）
                    "sample_count": m.sample_count,
                    "win_rate_1d": m.win_rate_1d, "win_rate_3d": m.win_rate_3d,
                    "hit_rate_3d": m.hit_rate_3d, "avg_3d": m.avg_3d, "avg_5d": m.avg_5d,
                    "status": m.status, "weight": m.weight, "advice": m.advice,
                    "last_updated": m.last_updated,
                }
                for m in masters
            ],
            "skill_weights": [
                {
                    "environment": w.environment, "strategy_type": w.strategy_type,
                    "strategy_name": _strategy_cn(w.strategy_type),
                    "horizon": _horizon_label(w.strategy_type),
                    "weight": w.weight, "status": w.status,
                    "sample_count": w.sample_count, "win_rate_3d": w.win_rate_3d,
                    "updated_round": w.updated_round, "last_updated": w.last_updated,
                }
                for w in weights
            ],
            "rounds": [
                {
                    "round_no": r.round_no, "trade_date": r.trade_date,
                    "environment": r.environment,
                    "total_records": r.total_records, "filled_records": r.filled_records,
                    "skill_stats": json.loads(r.skill_stats or "{}"),
                    "strategy_summary": json.loads(r.strategy_summary or "{}"),
                    "weight_changes": json.loads(r.weight_changes or "{}"),
                    "note": r.note, "created_at": r.created_at,
                }
                for r in rounds
            ],
            "goal_progress": _goal_progress(db),
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
        }
    finally:
        db.close()


def _goal_progress(db) -> dict:
    """整体达标进度：全池 3 日胜率 / 达标率 vs **整体口径**达标线。

    ⚠️ **口径声明**（2026-10-02 口径分叉台账 D3）——本函数**不是**三线判据 v2：
      本条 = 整体口径（全池、一律 3 日、只看胜率+达标率），
      三线 = 分线口径（LINE_TARGETS：各线自有窗口 + 盈亏比>1.5 + E(R)>0）。
      两者数值不可直接比较，返回体带 `caliber` / `caliber_note` 供前端与推送**按口径渲染**，
      **不要**按三线阈值来解读这里的 target_*。
    阈值真源 = `trading_style.EVOLUTION_TARGETS`（本函数不再硬编码）；
    该常量同时是进化强化权重判定线（evolution_service._write_skill），改一处两边同源。
    """
    from app.services import trading_style as _ts

    cfg = _ts.EVOLUTION_TARGETS                     # 真源：函数内取模块属性（可被测试打桩）
    target_w, target_h = cfg["win_rate"], cfg["hit_rate"]
    base = {
        "target_win": target_w, "target_hit": target_h,
        "caliber": cfg["caliber"], "caliber_note": cfg["caliber_note"],
    }

    from app.models.evolution import StrategyEvolution

    try:
        rows = db.execute(
            select(StrategyEvolution).where(StrategyEvolution.pct_3d.isnot(None))
        ).scalars().all()
        if not rows:
            return {**base, "samples": 0, "win_rate_3d": None, "hit_rate_3d": None,
                    "gap_win": None, "gap_hit": None, "status": "积累中"}
        n = len(rows)
        wins = sum(1 for r in rows if (r.pct_3d or 0) > 0)
        hits = sum(1 for r in rows if (r.pct_3d or 0) >= HIT_3D_THRESHOLD)
        wr = round(wins / n * 100, 1)
        hr = round(hits / n * 100, 1)
        gap_w = round(target_w - wr, 1)
        gap_h = round(target_h - hr, 1)
        if wr >= target_w and hr >= target_h:
            status = "达标"
        elif wr >= cfg["near_win_rate"] and hr >= cfg["near_hit_rate"]:
            status = "接近达标"
        else:
            status = "待提升"
        return {
            **base,
            "samples": n, "win_rate_3d": wr, "hit_rate_3d": hr,
            "gap_win": gap_w, "gap_hit": gap_h, "status": status,
        }
    except Exception:  # noqa: BLE001
        return {**base, "samples": 0, "win_rate_3d": None, "hit_rate_3d": None,
                "gap_win": None, "gap_hit": None, "status": "积累中"}


def get_strategy_weight(environment: str = "全部", strategy_type: str = "", board: str = "全部") -> float:
    """选股功能读取权重：当前环境×板块下该策略的加成权重（默认 1.0）。

    这是闭环的"返回机制"——各选股功能选股时调用此函数获取权重，
    对候选分数进行加权（强化>1 加分，淘汰<1 减分）。

    两级架构回退链（2026-08-28，b18）：
    (env, board, stype) 板块级 → (env, 全部, stype) L2总兜底 → (全部, board, stype)
    → (全部, 全部, stype) → 该策略任意记录（样本最多） → 1.0
    morning 能力维度（strategy_type='morning_dim:xx'）在 board='全部' 层读取。
    """
    if not strategy_type:
        return 1.0
    if strategy_type in INDEPENDENT_TACTICS:
        return 1.0  # 独立战法（微龙/A杀反抽）：不参与终极进化，权重恒中性
    from app.models.master_strategy import StrategySkillWeight

    db = SessionLocal()
    try:
        for env_try, board_try in (
            (environment, board),
            (environment, "全部"),
            ("全部", board),
            ("全部", "全部"),
        ):
            row = db.execute(
                select(StrategySkillWeight).where(
                    StrategySkillWeight.environment == env_try,
                    StrategySkillWeight.board == board_try,
                    StrategySkillWeight.strategy_type == strategy_type,
                )
            ).scalar_one_or_none()
            if row is not None:
                return row.weight or 1.0
        # 再回退：该策略任意记录（样本最多）——环境切换（牛/熊/震荡）时仍能读到权重
        row3 = (
            db.execute(
                select(StrategySkillWeight)
                .where(StrategySkillWeight.strategy_type == strategy_type)
                .order_by(StrategySkillWeight.sample_count.desc())
                .limit(1)
            )
            .scalar_one_or_none()
        )
        return (row3.weight or 1.0) if row3 is not None else 1.0
    finally:
        db.close()


def apply_evolution_weight(items: list[dict], strategy_type: str,
                           score_key: str = "score",
                           allow_elimination: bool = True,
                           board: str = "全部",
                           board_key: str | None = None) -> list[dict]:
    """选股功能统一接入中枢权重：按当前环境×板块读取权重，淘汰（<0.5）剔除整组，其余加权排序。

    items: 候选列表（dict）；score_key: 加权目标分数字段。
    board: 统一板块（默认 '全部' = L2 总兜底）；board_key: 若给出，则每只按 item[board_key]
    作为板块名逐只取权重（L1 板块级；调用方需先给 item 填充 board 字段），无则回退链。
    allow_elimination=False（独立功能，如早盘宝/尾盘宝）：权重<0.5 不剔除整组，且兜底为 1.0，
    避免独立功能被 master 历史胜率淘汰误伤——早盘宝/尾盘宝等依托自身竞价/盘面数据挑股，
    不该因 master 中枢对某策略的通用淘汰判罚（尤其早期样本拖累）而整体消失。
    返回加权后的列表（原地修改 items；统一权重淘汰时返回空列表）。
    这是闭环"返回机制"的统一入口——早盘宝/尾盘宝/选股器等全部经此加权。
    """
    from app.services.market_environment_service import get_market_environment

    env = "全部"
    try:
        env = get_market_environment().get("env", "全部")
    except Exception:  # noqa: BLE001
        pass
    if not items:
        return items

    def _apply_one(it: dict, w: float) -> None:
        it["weight"] = w
        if score_key in it and it.get(score_key) is not None:
            it[score_key] = round(float(it.get(score_key) or 0) * w, 1)

    if board_key:
        # L1 板块级：每只按自身板块取权重（回退链内部处理），不做整组淘汰
        for it in items:
            bd = str(it.get(board_key) or "全部")
            w = get_strategy_weight(environment=env, strategy_type=strategy_type, board=bd)
            if w < 0.5 and not allow_elimination:
                w = 1.0
            _apply_one(it, w)
        items.sort(key=lambda x: -(x.get(score_key) or 0))
        return items

    w = get_strategy_weight(environment=env, strategy_type=strategy_type, board=board)
    if w < 0.5:
        if not allow_elimination:
            w = 1.0  # 独立功能：不因 master 淘汰判罚而消失，兜底正常权重
        else:
            items[:] = []
            return items
    for it in items:
        _apply_one(it, w)
    items.sort(key=lambda x: -(x.get(score_key) or 0))
    return items


# 终极策略建仓三档（由状态/权重映射）：强化且权重≥1.3→重仓；稳定→分批；观察→开始建仓
_POSITION_PLAN = {
    "强化": ("重仓", lambda w: w >= 1.3),
    "稳定": ("分批建仓", lambda w: True),
    "观察": ("开始建仓", lambda w: True),
}
_INVALID = ("淘汰", "观察")  # 不作为建仓候选的状态基线


def _position_plan_for(status: str, weight: float) -> str:
    """由策略状态/权重映射建仓档位（开始/分批/重仓）。"""
    status = status or "观察"
    if status == "强化" and weight >= 1.3:
        return "重仓"
    if status == "强化":
        return "分批建仓"
    if status == "稳定":
        return "分批建仓"
    return "开始建仓"


def get_ultimate_strategy_plan(environment: str = "") -> dict:
    """终极策略建议（复盘单独展示）：全体策略之上的建仓/布局 + 收益推算 + 长短周期分类。

    数据源 = strategy_skill_weight（**策略级权重**，全体策略之上的终极权重：morning/tail/
    screener_xxx/industry/build_candidate/microdragon），按当前环境读取。
    - 按 horizon（短线/波段/长线）分类，筛选 强化/稳定/观察 的推荐策略
    - 每策略给建仓档位（开始/分批/重仓）、建议仓位（由权重映射）、收益推算（历史 avg 估）
    - tooltip：终极策略进化程度（进化状态总览），向"胜率达标"靠近。

    返回 {"horizons": [{key,label,items}], "evol_status": {...}}
    """
    from app.services.contracts.trading_contracts import HORIZON_META, horizon_of  # P1-c

    from app.models.master_strategy import StrategySkillWeight

    db = SessionLocal()
    try:
        env = environment
        if not env:
            try:
                from app.services.market_environment_service import get_market_environment

                env = get_market_environment().get("env", "全部")
            except Exception:  # noqa: BLE001
                env = "全部"
        # 汇总策略级权重（L2 总兜底层 board='全部'，即"全体策略之上"）：优先当前环境，其他环境补充显示
        # 排除 morning_dim/tail_dim 维度与独立战法（微龙/A杀反抽不参与终极进化）
        all_rows = db.execute(
            select(StrategySkillWeight).where(
                ~StrategySkillWeight.strategy_type.like("morning_dim:%"),
                ~StrategySkillWeight.strategy_type.like("tail_dim:%"),
                StrategySkillWeight.board == "全部",
                StrategySkillWeight.strategy_type.notin_(list(INDEPENDENT_TACTICS)),
            )
        ).scalars().all()
        # 每策略取一条：优先当前环境，其次任意
        best: dict[str, StrategySkillWeight] = {}
        for r in all_rows:
            st = r.strategy_type
            if st not in best:
                best[st] = r
            elif r.environment == env and best[st].environment != env:
                best[st] = r  # 当前环境优先
        rows = list(best.values())

        # 板块级达标组合（2026-08-28 定义落实）：终极策略 = 汇总所有板块独立进化(L1)中
        # 胜率达标(强化/稳定)的板块×策略组合。从 master_strategy 取 L1 达标行（board 非'全部'、
        # 非 morning_dim/tail_dim、非独立战法），挂到对应策略的 qualifiers 供展示/复盘。
        from app.models.master_strategy import MasterStrategy

        qual_rows = db.execute(
            select(MasterStrategy).where(
                MasterStrategy.status.in_(["强化", "稳定"]),
                MasterStrategy.board != "全部",
                ~MasterStrategy.board.like("morning_dim:%"),
                ~MasterStrategy.board.like("tail_dim:%"),
                MasterStrategy.strategy_type.notin_(list(INDEPENDENT_TACTICS)),
            )
        ).scalars().all()
        qual_by_st: dict[str, list[dict]] = {}
        for m in qual_rows:
            q = {
                "board": m.board,
                "status": m.status,
                "weight": m.weight,
                "win_rate_3d": m.win_rate_3d,
                "hit_rate_3d": m.hit_rate_3d,
                "sample_count": m.sample_count,
                "position_plan": _position_plan_for(m.status, m.weight or 1.0),
                "position_hint": _position_hint(_position_plan_for(m.status, m.weight or 1.0), m.weight or 1.0),
                "realized": _realized_winrates(db, m.strategy_type, board=m.board),  # 板块级建仓真实胜率验证
            }
            qual_by_st.setdefault(m.strategy_type, []).append(q)
        for lst in qual_by_st.values():
            lst.sort(key=lambda x: -(x["win_rate_3d"] or 0))

        # 按 horizon 分组
        by_horizon: dict[str, list[dict]] = {}
        for m in rows:
            h = horizon_of(m.strategy_type)
            if h not in by_horizon:
                by_horizon[h] = []
            position_plan = _position_plan_for(m.status, m.weight or 1.0)
            est_return = None
            if m.win_rate_3d is not None:
                est_return = {"window": "3日", "win_rate": m.win_rate_3d, "samples": m.sample_count}
            by_horizon[h].append({
                "strategy_type": m.strategy_type,
                "name": _strategy_cn(m.strategy_type),
                "horizon": h,
                "horizon_label": HORIZON_META.get(h, {}).get("label", ""),
                "environment": m.environment,
                "status": m.status,
                "weight": m.weight,
                "win_rate_3d": m.win_rate_3d,
                "sample_count": m.sample_count,
                "position_plan": position_plan,
                "position_hint": _position_hint(position_plan, m.weight or 1.0),
                "est_return": est_return,
                "qualifiers": qual_by_st.get(m.strategy_type, []),  # 板块级达标组合（L1 汇总）
                "perf": _perf_metrics(db, m.strategy_type),  # empyrical 绩效核验（sharpe/回撤/calmar）
                "realized": _realized_winrates(db, m.strategy_type),  # 建仓真实胜率验证（1/3/5日）
            })

        horizons = []
        for h in ["short", "short_mid", "mid", "mid_long", "long"]:
            if h in by_horizon:
                items = by_horizon[h]
                items.sort(key=lambda x: -(x["weight"] or 1.0))
                horizons.append({
                    "key": h,
                    "label": HORIZON_META.get(h, {}).get("label", ""),
                    "items": items,
                })
        evol_status = _goal_progress(db)
        return {"horizons": horizons, "evol_status": evol_status}
    finally:
        db.close()


def _realized_winrates(db, strategy_type: str, board: str | None = None) -> dict | None:
    """建仓真实胜率验证（2026-08-28 D6② 闭环）：终极策略建议建仓后，该策略（可限定板块）
    已回填的真实 1/3/5 日胜率/均收益——用真实数据验证建议质量，而非模拟。

    board 为 None 时统计全板块（策略级）；给定板块时按个股所属板块过滤（板块级组合验证）。
    """
    try:
        from app.models.evolution import StrategyEvolution

        rows = db.execute(
            select(StrategyEvolution).where(StrategyEvolution.strategy_type == strategy_type)
        ).scalars().all()
        filled = []
        for r in rows:
            if r.pct_1d is None and r.pct_3d is None and r.pct_5d is None:
                continue
            if board is not None:
                # 按板块过滤（与 run_evolution_round 分组口径一致）
                if strategy_type == "industry":
                    try:
                        bd = json.loads(r.factors or "{}").get("industry", "全部")
                    except Exception:  # noqa: BLE001
                        bd = "全部"
                elif strategy_type == "morning":
                    dims = {}
                    try:
                        dims = json.loads(r.factors or "{}").get("morning_dims", {})
                    except Exception:  # noqa: BLE001
                        dims = {}
                    bd = f"morning_dim:{list(dims.keys())[0]}" if dims else "全部"
                else:
                    bd = _board_of(db, r.ts_code)
                if bd != board:
                    continue
            filled.append(r)
        if len(filled) < 5:
            return None

        def _stat(field: str) -> tuple[float | None, float | None, int]:
            sub = [r for r in filled if getattr(r, field, None) is not None]
            if len(sub) < 5:
                return None, None, 0
            w = round(sum(1 for r in sub if (getattr(r, field) or 0) > 0) / len(sub) * 100, 1)
            a = round(sum((getattr(r, field) or 0) for r in sub) / len(sub), 2)
            return w, a, len(sub)

        w1, a1, n1 = _stat("pct_1d")
        w3, a3, n3 = _stat("pct_3d")
        w5, a5, n5 = _stat("pct_5d")
        return {
            "samples": len(filled),
            "win_1d": w1, "avg_1d": a1, "n_1d": n1,
            "win_3d": w3, "avg_3d": a3, "n_3d": n3,
            "win_5d": w5, "avg_5d": a5, "n_5d": n5,
        }
    except Exception:  # noqa: BLE001
        return None


def _position_hint(plan: str, weight: float) -> str:
    """建仓档位 → 人话提示。"""
    hints = {
        "重仓": f"终极策略强化(权重{weight})，可重仓布局，分批确认",
        "分批建仓": f"终极策略有效(权重{weight})，分批建仓，破位止损",
        "开始建仓": f"终极策略初步确认(权重{weight})，开始建仓，轻仓试探",
    }
    return hints.get(plan, "观察，待策略进化确认")


def _perf_metrics(db, strategy_type: str) -> dict | None:
    """empyrical 绩效核验（2026-08-28）：用策略已回填的 1 日收益样本序列计算
    sharpe/sortino/最大回撤/calmar——终极策略"神级"不只靠胜率，多维风险调整验证。

    语义：策略样本的日收益序列（选股日收益跨样本近似），样本<10 返回 None。
    """
    try:
        import empyrical as ep
        import numpy as np
    except Exception:  # noqa: BLE001
        return None
    try:
        from app.models.evolution import StrategyEvolution

        rows = db.execute(
            select(StrategyEvolution).where(
                StrategyEvolution.strategy_type == strategy_type,
                StrategyEvolution.pct_1d.isnot(None),
            )
        ).scalars().all()
        rets = [(r.pct_1d or 0) / 100.0 for r in rows]
        if len(rets) < 10:
            return None
        arr = np.array(rets, dtype=float)
        if float(np.std(arr)) <= 0:
            return None
        return {
            "samples": len(rets),
            "sharpe": round(float(ep.sharpe_ratio(arr)), 2),
            "sortino": round(float(ep.sortino_ratio(arr)), 2),
            "max_drawdown": round(float(ep.max_drawdown(arr)), 3),
            "calmar": round(float(ep.calmar_ratio(arr)), 2) if float(ep.annual_return(arr)) != 0 else None,
            "annual_return": round(float(ep.annual_return(arr)) * 100, 1),
        }
    except Exception:  # noqa: BLE001
        return None
