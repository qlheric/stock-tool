"""通用工具函数。"""
from app.core.constants import Market
from app.core.logging import get_logger

logger = get_logger("stocktool.utils.stock_code")

# 各市场前缀（2026-10-09 DSH 修）：原先只认 60/68/90 与 00/30/20，
# **ETF 与基金全部掉进 else 被默认成北交所** ⇒ `159100 → 159100.BJ` ✗、`510050 → 510050.BJ` ✗。
# 实测后果（2026-10-08 两融）：同一个 6 位码同时存在 `.BJ` 与正确后缀**两行** ⇒ **同一只票被算两次**
# （该日 `.BJ 578` 全部为错标、无一只真北交所）。前缀依据 = 库内实测
# （`margin_detail` 的 ETF 段：15/51/56/58/52；`stock_basic`/`kline_daily` 只含 60/00/30/68/92）。
_SH_PREFIXES = (
    "60", "68",                     # 沪市主板 / 科创板
    "90",                           # 沪市 B 股
    "50", "51", "52", "56", "58",   # 沪市 ETF / 基金 / REITs
    "11", "13",                     # 沪市可转债 / 国债
)
_SZ_PREFIXES = (
    "00", "30",                     # 深市主板 / 创业板
    "20",                           # 深市 B 股
    "15", "16", "18",               # 深市 ETF / 基金 / REITs
    "12",                           # 深市可转债
)
_BJ_PREFIXES = ("43", "83", "87", "88", "89", "82", "92")   # 北交所（含 92 新段）


def symbol_to_ts_code(symbol: str) -> str:
    """6 位证券代码 -> ts_code（600519 -> 600519.SH）。

    规则：沪市 60/68/90/50/51/52/56/58/11/13；深市 00/30/20/15/16/18/12；
    北交所 43/83/87/88/89/82/92。**未知前缀不再静默落 BJ** —— 打一行 WARNING 后按
    北交所兜底（向后兼容，同时让新码段**可见**，便于回头补映射）。

    ⚠️ **陷阱（2026-10-09 实测）**：本函数**只按前缀猜市场，无法区分指数与股票** ——
    例：指数 `000300.SH`（沪深300）与股票 `000001.SZ`（平安银行）前缀同为 `00`，
    判出来一个是 `.SZ` 一个是 `.SH`。⇒ **仅当你已知标的是股票/基金时使用**；
    涉及**指数**（`000016/000300/000852/000905` 等）必须由调用方**显式给出**正确后缀。
    """
    symbol = str(symbol).strip().zfill(6)
    if symbol.startswith(_SH_PREFIXES):
        market = Market.SH.value
    elif symbol.startswith(_SZ_PREFIXES):
        market = Market.SZ.value
    elif symbol.startswith(_BJ_PREFIXES):
        market = Market.BJ.value
    else:
        logger.warning("symbol_to_ts_code 未知前缀 ⇒ 按北交所兜底：%s（前缀表可能需补一段）", symbol)
        market = Market.BJ.value
    return f"{symbol}.{market}"

