"""席位匹配服务：营业部名称 → 游资（纯函数，不碰数据库）。

依赖 app.data.seat_map.SEATS，全部为无副作用的纯函数，可直接单测；
供龙虎榜 lhb_seat 行做"席位 → 游资"标签增强时调用。
"""
from __future__ import annotations

from app.data.seat_map import SEATS


def match_seat(name: str) -> list[dict]:
    """给定一个营业部名称，返回命中的游资列表 [{nick, style, premium}]。

    匹配规则：SEATS[nick]["seats"] 中任一关键词 in name（子串包含）即命中；
    空关键词（如"北京炒家"的 seats=[""]）不参与匹配，避免恒命中。
    """
    hits: list[dict] = []
    for nick, info in SEATS.items():
        if any(kw and kw in name for kw in info.get("seats", [])):
            hits.append({
                "nick": nick,
                "style": info["style"],
                "premium": info.get("premium"),
            })
    return hits


def match_seats(names: list[str]) -> dict[str, list[dict]]:
    """批量匹配：键=游资名，值=命中记录（每条含 nick 与 seat_name 原文）。

    未命中的名字不产生任何键；一个名字可命中多个游资（如福州六一中路席位
    同时命中"交易猿"与"六一中路"），会分别归入各自游资名下。
    """
    grouped: dict[str, list[dict]] = {}
    for name in names:
        for hit in match_seat(name):
            grouped.setdefault(hit["nick"], []).append({
                "nick": hit["nick"],
                "seat_name": name,
            })
    return grouped


def enrich_seats(seat_rows: list[dict]) -> list[dict]:
    """为每行 lhb_seat（含 seat_name 键）补充游资标签，返回处理后的行列表。

    每行新增字段（纯行级，不做整表汇总）：
    - youzi:            命中的游资昵称列表（可能为空列表）
    - youzi_style:      对应风格描述列表
    - youzi_premium:    对应溢价方向列表（None 表示无明确溢价方向）
    """
    out: list[dict] = []
    for row in seat_rows:
        new_row = dict(row)
        hits = match_seat(new_row.get("seat_name") or "")
        new_row["youzi"] = [h["nick"] for h in hits]
        new_row["youzi_style"] = [h["style"] for h in hits]
        new_row["youzi_premium"] = [h["premium"] for h in hits]
        out.append(new_row)
    return out
