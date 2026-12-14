"""策略自我进化 API 路由。"""
from fastapi import APIRouter

from app.services.evolution_service import get_evolution_dashboard, run_evolution
from app.services.master_strategy_service import get_master_dashboard, run_evolution_round

router = APIRouter(prefix="/evolution", tags=["evolution"])


@router.get("/dashboard")
def dashboard():
    """进化仪表盘：技能库（环境×策略×胜率×状态）+ 记录统计。"""
    try:
        return {"code": 0, "msg": "ok", "data": get_evolution_dashboard()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"进化数据获取失败: {exc}", "data": None}


@router.get("/line-progress")
def line_progress():
    """进化理想·三线达标进度（Q1：短线/波段/长线 胜率+盈亏比+E(R) 达标判定）。"""
    from app.services.evolution_service import line_progress as _line_progress

    try:
        return {"code": 0, "msg": "ok", "data": _line_progress()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"三线达标进度获取失败: {exc}", "data": None}


@router.get("/stage-validity")
def stage_validity(phase: str | None = None):
    """阶段有效性标注（2026-11-26 老大拍板「加」）。

    **不改选股、不加闸门**，只回答「某策略在某情绪阶段的历史胜率如何」：
    返回阶段警示（该阶段全策略平均胜率<40%或均收益<-2% ⇒ 排名参考价值低）
    与各策略的历史胜率/均收益/样本数。phase 省略 ⇒ 返回全部阶段。
    """
    from app.services.stage_validity import phase_validity as _phase_validity

    try:
        return {"code": 0, "msg": "ok", "data": _phase_validity(phase)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"阶段有效性获取失败: {exc}", "data": None}


@router.get("/line-progress-v2")
def line_progress_v2_route():
    """三线达标进度 v2（进化仪表盘 v2 设计稿 §5.3 定死契约）。

    返回 {lines, env, env_matrix}：
      - lines：短线/波段/长线 胜率/盈亏比/成本前 E(R)(er_gross)/成本后 E(R)(er_net)/成本落差(cost_impact)，
        换手率三字段（turnover_annual/annual_cost/net_annual_return）本批恒 null（待 DSH 口径）；
      - env：当前环境四态（current_state）+ 样本 + 仓位档位 + is_active_today/alert；
      - env_matrix：3 线 × 4 态 胜率/E(R) 矩阵，样本 < 20 落 env-insufficient。
    """
    from app.services.line_progress_v2 import line_progress_v2

    try:
        return {"code": 0, "msg": "ok", "data": line_progress_v2()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"三线进度 v2 获取失败: {exc}", "data": None}


@router.get("/replay-eval")
def replay_eval_route(date: str = ""):
    """回放评估读数（E3 评估通道 · 派单 `20260926-2240`）。

    为什么**另开路由**而不塞进 `line-progress-v2`（决策理由，交付件 §一 同）：
      ① v2 的返回形状是进化仪表盘 v2 设计稿 §5.3 **定死的契约**，其语义是「三线达标进度」；
         评估通道读数是**另一件事**（样本外对照/校准「秤」），语义不该混进已定契约；
      ② 两者**数据源不同**：v2 读库、本接口读**盘上 JSON**（窗口右界 = 回放表 MAX(trade_date)）
         ⇒ 混在一体会让同一响应里出现**两个数据日期**，而前端只有一个 `as_of` 位可挂
         （`AGENTS.md v1.8.72⑤` 面板级数据日期）；
      ③ 豆包前端块本就是「另开一块回放评估读数」（r459 §四）⇒ 独立面板配独立接口。

    **只读**：只读 `logs/replay_eval/replay_eval_<date>.json`，**不连库、不触发重算**。
    `date` 省略 ⇒ 盘上最新一件；给定但不存在 ⇒ 显式 `no_reading`（**不回落**）。
    """
    from app.services.replay_eval import read_reading

    try:
        return {"code": 0, "msg": "ok", "data": read_reading(date or None)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"回放评估读数获取失败: {exc}", "data": None}


@router.post("/run")
def run():
    """手动触发一次进化全流程（记录当日 → 回填 → 提炼）。"""
    try:
        return {"code": 0, "msg": "ok", "data": run_evolution()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"进化执行失败: {exc}", "data": None}


@router.get("/master")
def master():
    """策略中枢仪表盘：终极策略（环境×板块×策略）+ 权重下发 + 进化轮次。"""
    try:
        return {"code": 0, "msg": "ok", "data": get_master_dashboard()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"策略中枢获取失败: {exc}", "data": None}


@router.post("/master/run")
def master_run():
    """手动触发一轮中枢进化（汇总→验证→提炼→下发→记录轮次）。"""
    try:
        return {"code": 0, "msg": "ok", "data": run_evolution_round()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"策略中枢执行失败: {exc}", "data": None}


@router.get("/trading-styles")
def trading_styles():
    """炒股类型策略组合：短线/波段/长线 各自推荐策略 + 进化权重（周期匹配）。"""
    try:
        from app.services.trading_styles_view import trading_styles_with_weights  # P1-c: 展示层已迁出契约模块

        return {"code": 0, "msg": "ok", "data": trading_styles_with_weights()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"炒股类型获取失败: {exc}", "data": None}


@router.get("/ultimate-plan")
def ultimate_plan(environment: str = ""):
    """终极策略建议（全体策略之上，复盘单独展示）：建仓档位 + 收益推算 + 长短周期分类。"""
    try:
        from app.services.master_strategy_service import get_ultimate_strategy_plan

        return {"code": 0, "msg": "ok", "data": get_ultimate_strategy_plan(environment=environment)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"终极策略建议获取失败: {exc}", "data": None}


@router.get("/ultimate-strategy")
def ultimate_strategy(date: str = ""):
    """终极策略四层数据（混合动态策略：①决策 ②组合 ③执行 ④验证）。

    与 `/ultimate-plan`（静态达标板块汇总，旧终极策略）并存、不冲突：
    本 API 是「混合动态策略」的每日四层作战数据。
    """
    try:
        from app.services.ultimate_strategy_service import get_ultimate_strategy

        return {"code": 0, "msg": "ok", "data": get_ultimate_strategy(date or None)}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"终极策略四层数据获取失败: {exc}", "data": None}


@router.get("/ultimate-validation")
def ultimate_validation():
    """终极策略验证层（混合动态策略 3 年回测缓存，含各配置净值曲线）。"""
    try:
        from app.services.ultimate_strategy_service import get_validation

        return {"code": 0, "msg": "ok", "data": get_validation()}
    except Exception as exc:  # noqa: BLE001
        return {"code": 502, "msg": f"验证层获取失败: {exc}", "data": None}
