"""策略失效监控：滚动窗口胜率，检测策略近期是否走弱（参考性观察信号）。

顶尖投资者核心认知：策略会"失效"——曾经有效的因子/逻辑，会随市场结构变化而失效。
持续监控近 N 笔交易的真实胜率，若显著低于历史均值或绝对阈值，标记近期走弱，
提示用户关注并交由进化闭环调整。

⚠️ 重要：本项目靠进化闭环（权重+参数双通道）让策略**增强**，**绝不因短期胜率低而放弃策略**
（见 knowledge/decisions/2026-08-26-evolution-philosophy.md）。本监控输出的"近期走弱/疑似衰减"
只是**参考性观察信号**，不代表策略前景，更不代表该放弃——最终由进化决定策略走向。

注意：近 10 笔若集中在单日（如单日弱势市），样本代表性弱，可能误报；是否误报需人工判断。

判定逻辑（保守，宁可多提醒不漏报）：
- 近 10 笔胜率 < 40% → 近期走弱（参考）
- 近 10 笔胜率 比 历史整体胜率 低 15pt 以上 → 疑似衰减（参考）
- 否则 → 正常
"""
from app.core.logging import get_logger

logger = get_logger("strategy_monitor", "calc")

ROLLING_WINDOW = 10  # 滚动窗口笔数
FAIL_WIN_RATE = 40.0  # 绝对失效阈值（近10笔胜率<40%）
DECAY_GAP = 15.0  # 相对衰减阈值（比整体低15pt）


def monitor_strategy(rows_sorted_by_date) -> dict:
    """监控策略是否失效。

    输入：按 pick_date 升序的选股记录列表（每条含 pct_1d/pct_3d 等，需已回填）。
    输出：{status, recent_win, overall_win, recent_samples, note}

    status: normal（正常）/ decay（疑似衰减）/ fail（疑似失效）/ insufficient（数据不足）
    """
    # 只取已回填 1 日涨跌的记录
    filled = [r for r in rows_sorted_by_date if r.pct_1d is not None]
    if len(filled) < ROLLING_WINDOW:
        return {
            "status": "insufficient",
            "recent_win": None,
            "overall_win": None,
            "recent_samples": len(filled),
            "note": f"已回填 {len(filled)} 笔，不足 {ROLLING_WINDOW} 笔，暂无法判断",
        }

    def _win(sub):
        vs = [r.pct_1d for r in sub if r.pct_1d is not None]
        if not vs:
            return None
        return round(sum(1 for v in vs if v > 0) / len(vs) * 100, 1)

    overall_win = _win(filled)
    recent = filled[-ROLLING_WINDOW:]
    recent_win = _win(recent)

    if recent_win is None:
        return {"status": "insufficient", "recent_win": None, "overall_win": overall_win,
                "recent_samples": len(filled), "note": "数据异常"}

    # 判定（注意：这些是"参考性观察信号"，不代表策略前景——项目靠进化闭环增强策略，
    # 绝不因短期胜率低而放弃策略，见 knowledge/decisions/2026-08-26-evolution-philosophy.md）
    if recent_win < FAIL_WIN_RATE:
        status = "fail"
        note = f"近 {len(recent)} 笔胜率 {recent_win}%（<40%）偏低，策略近期表现弱，建议观察并交由进化调整（勿轻言放弃）"
    elif overall_win is not None and (overall_win - recent_win) >= DECAY_GAP:
        status = "decay"
        note = f"近 {len(recent)} 笔胜率 {recent_win}% 较整体 {overall_win}% 下降 {overall_win - recent_win}pt，近期走弱，建议关注并交进化调整"
    else:
        status = "normal"
        note = f"近 {len(recent)} 笔胜率 {recent_win}%，策略运行正常"

    return {
        "status": status,
        "recent_win": recent_win,
        "overall_win": overall_win,
        "recent_samples": len(recent),
        "note": note,
    }


ENV_UNKNOWN = "unknown"  # env_map 中缺失日期时的兜底环境标签


def _env_label(env: str) -> str:
    """环境标签转中文描述；unknown 用"未知环境"避免出现"unknown市"。"""
    return "未知环境" if env == ENV_UNKNOWN else f"{env}市"


def monitor_by_environment(rows_sorted_by_date, env_map: dict) -> dict:
    """按市场环境分层监控策略失效。

    同一策略在不同市场环境（牛/震荡/熊）下有效性可能不同——牛市有效、震荡市可能失效。
    按 env_map 把记录分组后，每组单独调用 monitor_strategy 判定，定位策略在哪种环境下失效。

    输入：
    - rows_sorted_by_date：按 pick_date 升序的选股记录（每条含 pick_date/pct_1d，需已回填）
    - env_map：{pick_date: 环境标签}，环境标签 ∈ {"牛", "震荡", "熊", "unknown"}
    输出：
    - total：记录总数
    - by_env：{环境标签: monitor_strategy 输出}，键只含实际出现的环境，各组仍按日期升序
    - failed_envs：status=="fail" 的环境列表
    - decayed_envs：status=="decay" 的环境列表
    - note：总结句
    """
    # 按环境分组（输入已按日期升序，遍历顺序即日期升序，故各组内仍升序）
    grouped = {}  # env -> [rows]
    for r in rows_sorted_by_date:
        env = env_map.get(r.pick_date, ENV_UNKNOWN)
        grouped.setdefault(env, []).append(r)

    by_env = {env: monitor_strategy(sub) for env, sub in grouped.items()}

    failed_envs = [env for env, res in by_env.items() if res["status"] == "fail"]
    decayed_envs = [env for env, res in by_env.items() if res["status"] == "decay"]

    # 总结句（参考信号，非放弃依据）：失效优先、其次衰减，按分组出现顺序拼接
    parts = []
    for env, res in by_env.items():
        if res["status"] == "fail":
            parts.append(
                f"{_env_label(env)}策略近期走弱（近{res['recent_samples']}笔胜率{res['recent_win']:g}%），"
                f"建议{_env_label(env)}观察并交进化调整（勿轻言放弃）"
            )
        elif res["status"] == "decay":
            parts.append(
                f"{_env_label(env)}策略近期走弱（近{res['recent_samples']}笔胜率{res['recent_win']:g}%），建议关注并交进化调整"
            )
    note = "；".join(parts) if parts else "各市场环境下策略运行正常"

    return {
        "total": len(rows_sorted_by_date),
        "by_env": by_env,
        "failed_envs": failed_envs,
        "decayed_envs": decayed_envs,
        "note": note,
    }
