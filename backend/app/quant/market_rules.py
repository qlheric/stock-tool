"""A 股市场规则引擎（量化引擎地基②）。

抄 Vibe-Trading `agent/backtest/engines/china_a.py:40-75,157-204`，按本仓数据口径落地：

- 涨跌停幅度：主板 ±10% / 创业板(30) 科创板(68) ±20% / 北交所(8/4/92) ±30%
  （**ST 无专属档位** —— 旧 `ST ±5%` 已于 2026-09-24 整体废除，依据见 `limit_pct` docstring）
- T+1：当日买入不可当日卖
- 禁做空（A 股无个股做空）
- 一手 = 100 股
- 成本：佣金万2.5（最低5元）+ 印花税万5（仅卖出）+ 过户费万0.1（双向）
- 滑点：买入加价、卖出减价（可配，默认 0.1%）

价格一律用 Decimal，与 `emotion_service._limit_price` **同口径**：
- 北交所（8/4/92）：**向下截断 ROUND_DOWN**
- 其它板（含 ST）：**ROUND_HALF_UP**

（2026-09-23 DSH 用官方 `zt_pool`/`dt_pool` 全窗口独立复算坐实，见 `_rounding_for`。
修前本模块恒用 HALF_UP ⇒ 北交所一字板伪造成交，方向系统性乐观。）
"""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

# ---------- 涨跌停幅度 ----------

# 按代码前缀判定板块（A 股规则，抄 Vibe-Trading china_a.py:157-175）
_BJ_PREFIXES = ("8", "4", "92")
_LIMIT_PCT = {
    "30": Decimal("0.20"),   # 创业板 ±20%
    "68": Decimal("0.20"),   # 科创板 ±20%
    "8": Decimal("0.30"),    # 北交所 ±30%
    "4": Decimal("0.30"),    # 北交所 ±30%
    "92": Decimal("0.30"),   # 北交所 ±30%
    "default": Decimal("0.10"),  # 主板 ±10%
}
# 注：旧 `_ST_LIMIT_PCT = Decimal("0.05")` 已于 2026-09-24 删除（ST 档位不再存在，详见 `limit_pct`）。


def _code6(ts_code: str) -> str:
    """取 6 位纯代码（去交易所后缀）。"""
    return (ts_code or "").split(".")[0].zfill(6)


def is_bj(ts_code: str) -> bool:
    """是否北交所（8/4/92 开头）。"""
    return _code6(ts_code).startswith(_BJ_PREFIXES)


def limit_pct(ts_code: str, is_st: bool = False) -> Decimal:
    """涨停幅度（小数，如 0.10）。**只按代码前缀分板**。

    **`is_st` 是显式 no-op**（2026-09-24 起）：参数**保留签名**（调用方一个都不用动），
    但**不再参与任何判定** —— ST 专属档位已整体废除，**不是「5% 改成 10%」**。

    为什么废除而不是改值（规则源三源一致 ＋ 自有行情数据反证）：
    - 沪深主板 ST **2026-07-06 起 5% → 10%**（[上海金融官网 2026-07-02 转载澎湃](https://jrj.sh.gov.cn/ZXYW178/20260702/a8fb63ac6e9e49f9a47a4024a98fd7fb.html)）；
      创业板/科创板 ST = **20%**；北交所 ST = **30%**。
      ⇒ **分层后 ST 与所属板块普通股完全同档**（主板 10%/10、创业板 20%/20、科创板 20%/20、北交所 30%/30）
      ⇒ `is_st` 对涨跌幅**已不再产生任何影响**，留着分支只会让「同一事实两处口径」。
    - 自有数据反证（`kline_daily` 窗口 2026-08-01 起 · 名含 ST 204 只 / 7,678 行 · 只读量具
      `scripts/dsh_st_limit_dual_control.py`）：主板 ST 最大 |Δ| = **10.47%**
      （`002717.SZ *ST岭南` 0.86 → 0.95）、创业板 `300430.SZ *ST益通` **+20.00%**、
      科创板 `688496.SH *ST清越` **−20.55%** ⇒ **「ST 一律 5%」被市场数据直接证伪**
      （旧 5% 档下 586 行真实成交被判「非法报价」）。
    - 前置核实已由 DSH 完成（派单 `20260924-0024` §三）：**无残留 ST 专属档位**
      （退市整理期 10%／北交所风险警示是量约束非价约束／前 5 日无限制属另一单 `20260924-0032` 的缺口面）。
    """
    code = _code6(ts_code)
    for prefix in ("30", "68", "92"):
        if code.startswith(prefix):
            return _LIMIT_PCT[prefix]
    if code.startswith(("8", "4")):
        return _LIMIT_PCT["8"]
    return _LIMIT_PCT["default"]


def _rounding_for(ts_code: str) -> str:
    """涨跌停价取整方向（**按板分档**，与 `emotion_service._limit_price` 同口径）。

    2026-09-23 DSH 独立复算（官方池全窗口实证 · `scripts/dsh_bj_rounding_probe.py`）：

    - **北交所（8/4/92）：向下截断 `ROUND_DOWN`。** 23 家官方 `zt_pool` 北交所成员中
      **13 家只被截断命中、0 家只被 half-up 命中**。
    - **其它板：`ROUND_HALF_UP`。**（ST 自 2026-09-24 起按所属板块走，无独立档位 ⇒ 取整方向亦随板块）
      主板 2141 家中 1044 家只被 half-up 命中、
      **0 家**只被截断命中；创业板 44/0、科创板 17/0；跌停侧（`dt_pool` 207 行）主板 87/0。
    - 修前本模块**恒用 HALF_UP** ⇒ 北交所一字板被判「可买」= 回测**伪造成交**，
      且方向**系统性乐观**（P0-1，Claude R365 复核查出）。
    """
    return ROUND_DOWN if is_bj(ts_code) else ROUND_HALF_UP


def _round_price(v: Decimal, ts_code: str = "") -> Decimal:
    """涨跌停价取整到分（A 股最小变动 0.01 元），方向按板（见 `_rounding_for`）。

    ts_code 省略时按主板口径（HALF_UP）—— 仅用于滑点等**非监管价**场景，勿用于涨跌停判定。
    """
    return v.quantize(Decimal("0.01"), rounding=_rounding_for(ts_code))


def limit_prices(pre_close: float | Decimal, ts_code: str, is_st: bool = False) -> tuple[Decimal, Decimal]:
    """由昨收价算 (涨停价, 跌停价)。pre_close 为 None/<=0 时返回 (None, None)。

    `is_st` 原样透传给 `limit_pct`（**当前是 no-op**，见其 docstring）——
    两档 ST 与板块普通股同档，故传 True/False 结果**必然相同**。
    """
    if pre_close is None:
        return None, None  # type: ignore[return-value]
    pc = Decimal(str(pre_close))
    if pc <= 0:
        return None, None  # type: ignore[return-value]
    pct = limit_pct(ts_code, is_st)
    return (
        _round_price(pc * (Decimal("1") + pct), ts_code),
        _round_price(pc * (Decimal("1") - pct), ts_code),
    )


def can_buy_at(price: float | Decimal, pre_close: float | Decimal, ts_code: str, is_st: bool = False) -> bool:
    """涨停封板判定：价格 >= 涨停价 ⇒ 买不进（回测必须建模，抄 Vibe-Trading china_a.py:98-154）。

    注意：这里用 >= 而非 ==，防一字板（开盘即涨停）与浮点边界。
    """
    up, _ = limit_prices(pre_close, ts_code, is_st)
    if up is None:
        return True  # 无昨收 ⇒ 无法判涨跌停，放行（宁缺毋滥不适用，缺数据时由上层处理）
    return Decimal(str(price)) < up


def can_sell_at(price: float | Decimal, pre_close: float | Decimal, ts_code: str, is_st: bool = False) -> bool:
    """跌停封板判定：价格 <= 跌停价 ⇒ 卖不出。"""
    _, down = limit_prices(pre_close, ts_code, is_st)
    if down is None:
        return True
    return Decimal(str(price)) > down


# ---------- 申报数量（**按板** · 派单 `20260924-0008` §一.3） ----------

LOT_SIZE = 100        # 一手 = 100 股（沪深主板 / 创业板申报单位）
STAR_MIN_LOT = 200    # 科创板最低申报数量
BJ_MIN_LOT = 100      # 北交所最低申报数量


def is_valid_lot(qty: float | int, ts_code: str) -> bool:
    """申报数量是否**合法**（按板分档）—— `Ledger.buy` 与 `round_lot` **共用本判据**。

    | 板块 | 规则 | 合法示例 |
    |:--|:--|:--|
    | 沪深主板 / 创业板 | 100 股或其整数倍 | 100 / 200 / 1000 |
    | 科创板（`68` 前缀） | **≥200 股**，超出部分**以 1 股递增** | 200 / 201 / 250 |
    | 北交所（`8/4/92`） | **≥100 股**，**以 1 股递增** | 100 / 150 / 333 |

    出处（DSH 已亲核 · 派单 `20260924-0008` §一.3）：
    [证监会北京局《科创板股票交易规则必知》](https://www.csrc.gov.cn/beijing/c105536/c1257402/content.shtml) ·
    [上交所科创板特别规定](https://www.sse.com.cn/lawandrules/sselawsrules/repeal/rules/c/10118601/files/f6fc4a1d4c1f469183a013c4dc36a535.pdf) ·
    [北交所投教](http://edu.18.cn/a/202207142450086271.html)。

    **`ts_code` 必填、无默认值**：默认按主板处理会让科创板生成 100 股（**非法申报**）、
    北交所把 150 股砍成 100（**少买 1/3**）⇒ 静默默认 = 一个看不见的口径（v1.8.71① 同族）。
    """
    code = _code6(ts_code)
    q = float(qty)
    if q <= 0 or q != int(q):
        return False
    q = int(q)
    if code.startswith("68"):          # 科创板
        return q >= STAR_MIN_LOT
    if is_bj(ts_code):                 # 北交所
        return q >= BJ_MIN_LOT
    return q % LOT_SIZE == 0           # 沪深主板 / 创业板


def round_lot(qty: float | int, ts_code: str) -> int:
    """把「想要的股数」取整成**该板合法的申报数量**（取 ≤ qty 的最大合法量；取不到 ⇒ 0）。

    - 沪深主板 / 创业板：向下取整到整手（150 → 100；< 100 → 0）
    - 科创板：< 200 ⇒ **0**（无可申报量，即「拒单」）；≥ 200 ⇒ 整数股（250.7 → 250，1 股递增）
    - 北交所：< 100 ⇒ 0；≥ 100 ⇒ 整数股（**150 → 150**，1 股递增）

    **`ts_code` 必填（2026-09-24 · 派单 `20260924-0008` §一.3）**：旧单参签名 `round_lot(qty)`
    **已删除** ⇒ 调用方漏传会直接 `TypeError`，**显式失败而非静默按主板处理**。
    （修前单参版一律 `int(qty//100)*100`：科创板会生成 100 股非法申报、北交所把 150 砍成 100。）
    """
    q = int(float(qty))
    if q <= 0:
        return 0
    code = _code6(ts_code)
    if code.startswith("68"):              # 科创板：1 股递增，最低 200
        return q if q >= STAR_MIN_LOT else 0
    if is_bj(ts_code):                     # 北交所：1 股递增，最低 100
        return q if q >= BJ_MIN_LOT else 0
    return q // LOT_SIZE * LOT_SIZE        # 沪深主板 / 创业板：整手


# ---------- 交易成本 ----------

COMMISSION_RATE = Decimal("0.00025")   # 佣金 万2.5
COMMISSION_MIN = Decimal("5")          # 最低 5 元
STAMP_TAX_RATE = Decimal("0.0005")     # 印花税 万5（仅卖出）
TRANSFER_FEE_RATE = Decimal("0.00001") # 过户费 万0.1（双向）
SLIPPAGE_RATE = Decimal("0.001")       # 滑点 0.1%（买入加价、卖出减价，可配）


def commission(amount: Decimal) -> Decimal:
    """佣金 = max(amount × 万2.5, 5 元)。"""
    if amount <= 0:
        return Decimal("0")
    return max(amount * COMMISSION_RATE, COMMISSION_MIN)


def stamp_tax(amount: Decimal, side: str) -> Decimal:
    """印花税：仅卖出收万5。side ∈ {buy, sell}。"""
    if side == "sell":
        return amount * STAMP_TAX_RATE
    return Decimal("0")


def transfer_fee(amount: Decimal) -> Decimal:
    """过户费：双向万0.1。"""
    return amount * TRANSFER_FEE_RATE


def trade_fee(amount: Decimal, side: str) -> Decimal:
    """单笔总费用 = 佣金 + 印花税 + 过户费。"""
    return commission(amount) + stamp_tax(amount, side) + transfer_fee(amount)


def slippage_price(price: float | Decimal, side: str, rate: Decimal = SLIPPAGE_RATE) -> Decimal:
    """滑点：买入加价、卖出减价。side ∈ {buy, sell}。"""
    p = Decimal(str(price))
    if side == "buy":
        return _round_price(p * (Decimal("1") + rate))
    return _round_price(p * (Decimal("1") - rate))
