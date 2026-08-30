"""B3 涨停情绪纯函数（可单测，不依赖数据库 / 第三方库）。

- merge_zt_detail: 把同花顺揭秘的题材/板型/封板率/高度并入涨停池
- calc_sentiment: 打板情绪速算（炸板率 / 连板高度 / 连板梯队 / 晋级率）
"""


def merge_zt_detail(zt_rows: list[dict], ths_rows: list[dict]) -> list[dict]:
    """按 symbol 把同花顺揭秘字段并入涨停池行。

    只有 ths 里存在对应 symbol 时才合并；zt 行缺该 symbol 则保持原样。
    返回合并后的 zt 列表（行浅拷贝，不污染入参）。
    """
    ths_by_symbol = {r["symbol"]: r for r in ths_rows}
    out = []
    for zt in zt_rows:
        row = dict(zt)
        ths = ths_by_symbol.get(zt.get("symbol"))
        if ths is not None:
            for key in ("reason", "board_type", "seal_rate", "high_days"):
                if key in ths:
                    row[key] = ths[key]
        out.append(row)
    return out


def calc_sentiment(zt_rows, zb_rows, dt_rows, yzt_rows) -> dict:
    """打板情绪速算：涨停/炸板/跌停家数 + 炸板率 + 连板高度 + 梯队 + 晋级率。"""
    zt_n = len(zt_rows)
    zb_n = len(zb_rows)
    dt_n = len(dt_rows)

    # 炸板率 %（炸板 / (涨停 + 炸板)）
    denom = zt_n + zb_n
    break_rate = round(zb_n / denom * 100, 1) if denom else 0.0

    # 最高连板
    max_height = max((r.get("limit_days") or 0 for r in zt_rows), default=0)

    # 连板梯队 {板数: 家数}
    ladder: dict[int, int] = {}
    for r in zt_rows:
        d = r.get("limit_days")
        if d is not None:
            ladder[d] = ladder.get(d, 0) + 1

    # 晋级率（昨涨停今仍涨停 / 昨涨停总数），无昨涨停数据则 None
    promote_rate = None
    if yzt_rows:
        promoted = sum(1 for r in yzt_rows if (r.get("pct") or 0) >= 9.8)
        promote_rate = round(promoted / len(yzt_rows) * 100, 1)

    return {
        "zt_count": zt_n,
        "zb_count": zb_n,
        "dt_count": dt_n,
        "break_rate": break_rate,
        "max_height": max_height,
        "ladder": dict(sorted(ladder.items())),
        "promote_rate": promote_rate,
    }
