"""通用工具函数。"""
from app.core.constants import Market


def symbol_to_ts_code(symbol: str) -> str:
    """6 位股票代码 -> ts_code（600519 -> 600519.SH）。

    规则：60/68 开头 -> 上海；00/30 开头 -> 深圳；4/8/92 开头 -> 北京。
    """
    symbol = symbol.zfill(6)
    if symbol.startswith(("60", "68", "90")):
        market = Market.SH.value
    elif symbol.startswith(("00", "30", "20")):
        market = Market.SZ.value
    else:
        market = Market.BJ.value
    return f"{symbol}.{market}"
