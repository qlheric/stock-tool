"""AkShare 免费数据源适配器（主源，K线多源容错）。

接口参考：
- 股票列表:  ak.stock_info_a_code_name()            -> code, name（新浪）
- 日K线主源: ak.stock_zh_a_daily(symbol, start_date, end_date, adjust)
              -> date open high low close volume amount ...（新浪）
  注意：东方财富 stock_zh_a_hist 接口在本环境被服务端断开；新浪单源断网即挂。
- 日K线备用: 腾讯 web.ifzq.gtimg.cn（qfqday，2026-08-27 实测可靠）
              -> [date, open, close, high, low, vol(手)]，无 amount

多源容错：主源新浪失败/空 → 自动切腾讯备用源（_get_kline_daily_tx）；
主源非空但滞后缺尾日（收盘后当日数据应到未到）→ expect_today=True 时用腾讯补尾日。
根治断网时单源依赖导致 K 线缺失。腾讯 qfqday 前复权，amount 置 None。

🔴 来源判空 + 全形入参归一 + 冗余失败可见化（2026-09-29）：
- **判空守卫**：每个源分支**取列/解析之前**先判 `df is None or getattr(df, "empty", False)`
  ⇒ 视为「该源无数据」⇒ 切下一源（不再让空 DataFrame 走到列访问而抛 KeyError）。
- **全形入参归一**：入口 `get_kline_daily` 用 `normalize_symbol` 剥 `.SH/.SZ/.BJ`
  与前缀 ⇒ 下游 `to_tx_symbol` 不会再产 `sh689009.SH`（腾讯 param error ⇒ 恒返 0 行）。
- **冗余失败可见化**：主源失败/返空而备用源承接时打一条日志。
- **可 grep 稳定前缀 = `[K线源]`**，三类文案（**2026-10-08 级别降噪后**）：
  ① `主源(新浪)返空 ⇒ 已切源`（该源无数据、非源缺）② `主源(新浪)失败 ⇒ 备用源(腾讯)承接`
  （单源运行，统计用）③ `全部源返空 ⇒ 源缺`。三行均带 `symbol` 与日期区间。
- 🔻 **降噪口径（2026-10-08 实测定案）**：①② ＝ **正常兜底** ⇒ 打 **INFO**；**只有** ③
  「全部源返空 ⇒ 源缺」＝ **真缺口** ⇒ 打 **WARNING**。
  实况依据：2026-10-08 收盘后 ①② 共 **8,012 行 WARNING**（主源返空 7,172 次、备用承接 7,171 次，
  「两源都失败」仅 **4 只停牌票**）⇒ 若不分级，**真错会被噪音淹没**。
  统计「当日单源运行次数」（INFO 也在日志里，grep 不受影响）：
  `Select-String -Path logs\\data-*.log -Pattern '\\[K线源\\] 主源\\(新浪\\)失败 ⇒ 备用源\\(腾讯\\)承接'`
  统计「真缺口」：`Select-String -Path logs\\data-*.log -Pattern '\\[K线源\\] 全部源返空'`

新浪返回字段换算约定：
- volume 单位是"股"，入库统一为"手"（÷100）
- pct_chg / pre_close 由 close 序列推算
"""
import datetime as dt
import json

import akshare as ak
import requests

from app.collectors.base import BaseAdapter, SourceFormatError, retry
from app.collectors._timeout_patch import (  # noqa: F401  全局 15s 超时补丁（get/post/Session）
    _DEFAULT_TIMEOUT,
)
from app.core.logging import get_logger

logger = get_logger("akshare", "data")


def normalize_date_arg(d: str) -> str:
    """把日期入参归一到 `YYYY-MM-DD`。

    🔴 事故背景（2026-09-29 定位）：`get_kline_daily` 的 `start_date` 由调用方传
    `YYYY-MM-DD`（如 `fetch_service.py` 的 `start`），而 `end_date` 缺省时曾用
    `%Y%m%d` 生成 ⇒ 腾讯备用源 URL 变成 `...,day,2026-09-12,20260929,640,qfq`
    （混合格式）⇒ **腾讯恒返 0 行**。实测三形态：dash_dash=19（正常）/
    dash_plain=0 / plain_plain=0 ⇒ 全市场日 K 实际只剩新浪单源、无冗余；
    CDR（如 689009.SH 九号公司）主源抛 JSONDecodeError 后切备用源必得 0 行。
    腾讯实测**带横杠可用** ⇒ 统一到 `YYYY-MM-DD`，且 `end_date is None`
    时也不再引入混用。**不改主源（新浪）既有调用形态**（其内部自行
    `.replace("-","")`，两种格式都兼容）。
    """
    s = str(d).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s


def to_sina_symbol(symbol: str) -> str:
    """600519 -> sh600519；000001 -> sz000001；920000 -> bj920000（新浪接口要求市场前缀）。"""
    symbol = symbol.zfill(6)
    if symbol.startswith(("5", "60", "68", "90")):  # 5=沪ETF，60=沪主板，68=科创板，90=沪B
        return f"sh{symbol}"
    if symbol.startswith(("43", "83", "87", "88", "92", "4", "8")):
        return f"bj{symbol}"
    return f"sz{symbol}"


def to_tx_symbol(symbol: str) -> str:
    """600519 -> sh600519；000001 -> sz000001；920000 -> bj920000（腾讯前缀规则）。

    ⚠ **必须传裸码**：本函数只补前缀、不剥后缀 ⇒ 传全形 `689009.SH` 会产出
    `sh689009.SH`（腾讯 `param error` ⇒ 恒返 0 行）。入口 `get_kline_daily`
    已用 `normalize_symbol` 归一，此处不再重复容错。
    """
    symbol = symbol.zfill(6)
    if symbol.startswith(("5", "60", "68", "90")):  # 5=沪ETF，60=沪主板，68=科创板，90=沪B
        return f"sh{symbol}"
    if symbol.startswith(("43", "83", "87", "88", "92", "4", "8")):
        return f"bj{symbol}"
    return f"sz{symbol}"


def normalize_symbol(symbol: str) -> str:
    """把股票入参归一为**裸 6 位码**（大小写不敏感，只剥市场标记、不做解码、不改口径）。

    🔴 事故背景（2026-09-29 定位）：`to_tx_symbol("689009.SH")` → `sh689009.SH`
    ⇒ 腾讯备用源 `param error` ⇒ **带后缀全形入参恒返 0 行**（生产调用方均传裸码，
    故此前无症状，属隐患）。**对裸码的既有行为逐字节不变**（`600519` → `600519`）。

    支持三种写法：`689009.SH` / `689009.sz` / `SH689009` / `sh689009` / `689009`。
    """
    s = str(symbol).strip()
    if "." in s:  # 后缀式：689009.SH / 689009.sz / 689009.bj
        s = s.split(".", 1)[0]
    if len(s) > 6 and s[:2].lower() in ("sh", "sz", "bj"):  # 前缀式：sh689009 / SZ000001
        s = s[2:]
    return s


class AkshareAdapter(BaseAdapter):
    name = "akshare"

    def __init__(self, rate_limit_interval: float = 0.8):
        super().__init__(rate_limit_interval=rate_limit_interval)

    # ---------- 股票列表 ----------

    @retry(max_tries=3)
    def get_stock_list(self) -> list[dict]:
        """全量 A 股代码与名称列表。"""
        self._throttle()
        df = ak.stock_info_a_code_name()
        records = []
        for _, row in df.iterrows():
            code = str(row["code"]).zfill(6)
            records.append({"symbol": code, "name": str(row["name"]).strip()})
        logger.info("AkShare 股票列表获取完成，共 %d 只", len(records))
        return records

    # ---------- 日K线 ----------

    def _get_kline_daily_sina(
        self, symbol: str, start_date: str, end_date: str, adjust: str
    ) -> list[dict]:
        """新浪源日K线（主源）。"""
        self._throttle()
        df = ak.stock_zh_a_daily(
            symbol=to_sina_symbol(symbol),
            start_date=start_date.replace("-", ""),
            end_date=end_date.replace("-", ""),
            adjust=adjust,
        )
        # 🔴 来源判空守卫（2026-09-29）：**取列/解析之前**先判空 ⇒ 视为「该源无数据」。
        # 事故：akshare 返空 DataFrame 却仍访问列 ⇒ KeyError 'date' / No value to decode
        # 被上层误当「源缺」。每源一行 WARNING，文案可区分「该源返空 ⇒ 已切源」与「全部源返空 ⇒ 源缺」。
        if df is None or getattr(df, "empty", False):
            logger.warning(
                "[K线源] 主源(新浪)返空 ⇒ 已切源: %s | %s ~ %s", symbol, start_date, end_date
            )
            return []
        df = df.reset_index(drop=True)
        records = []
        prev_close = None
        for _, row in df.iterrows():
            close = float(row["close"])
            rec = {
                "trade_date": str(row["date"])[:10],
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": close,
                "vol": float(row["volume"]) / 100.0,  # 股 -> 手
                "amount": float(row["amount"]),
                "pre_close": prev_close,
                "change": round(close - prev_close, 4) if prev_close is not None else None,
                "pct_chg": round((close / prev_close - 1) * 100, 4) if prev_close else None,
            }
            records.append(rec)
            prev_close = close
        return records

    def _get_kline_daily_tx(
        self, symbol: str, start_date: str, end_date: str, adjust: str = "qfq"
    ) -> list[dict]:
        """腾讯源日K线（备用源，2026-08-27 实测可靠）。qfqday 前复权。

        腾讯 qfqday 每行 = [date, open, close, high, low, vol(手)]；无 amount。
        """
        self._throttle()
        tx = to_tx_symbol(symbol)
        url = (
            "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
            f"?param={tx},day,{start_date},{end_date},640,{adjust or 'qfq'}"
        )
        try:
            resp = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
            resp.raise_for_status()
            data = json.loads(resp.text)
            k = (data.get("data") or {}).get(tx, {})
            rows = k.get("qfqday") or k.get("day") or []
        except Exception as exc:  # noqa: BLE001
            logger.warning("腾讯备用源日K失败 %s: %s", symbol, exc)
            return []
        # 🔴 来源判空守卫（2026-09-29）：与主源同口径 —— 解析出空 rows 视为「该源无数据」。
        # 必须放在 rows 迭代**之前**：空 rows 本会静默产出 []（`param error`/停牌/无数据
        # 三者同形、静默不可见），现在留一行 WARNING 便于判「备用源也空」。
        if not rows:
            logger.warning(
                "[K线源] 备用源(腾讯)返空: %s | %s ~ %s | code=%s", symbol, start_date, end_date, tx
            )
            return []
        records = []
        prev_close = None
        for r in rows:
            try:
                d = str(r[0])[:10]
                o = float(r[1]); c = float(r[2]); h = float(r[3]); l = float(r[4])
                v = float(r[5])  # 手（腾讯已是手）
            except (IndexError, TypeError, ValueError):
                continue
            records.append({
                "trade_date": d,
                "open": o, "high": h, "low": l, "close": c,
                "vol": v,  # 腾讯已是手
                "amount": None,
                "pre_close": prev_close,
                "change": round(c - prev_close, 4) if prev_close is not None else None,
                "pct_chg": round((c / prev_close - 1) * 100, 4) if prev_close else None,
            })
            prev_close = c
        return records

    def get_kline_daily(
        self,
        symbol: str,
        start_date: str,
        end_date: str | None = None,
        adjust: str = "qfq",
        expect_today: bool = False,
    ) -> list[dict]:
        """单只股票日K线（前复权）。**多源容错**：主源新浪 → 失败/空/滞后切腾讯备用源。

        根治断网时新浪单源导致 K 线缺失（进化数据链脆弱）。
        expect_today=True 时，主源非空但缺尾日（如收盘后新浪仍只到 T-1）→ 用腾讯补当日尾行；
        默认 False 保持原行为（盘中半根 K 不入库，宁缺毋滥），由盘后/心跳路径显式传入。
        """
        if end_date is None:
            end_date = dt.date.today().strftime("%Y-%m-%d")
        # 🔴 入口自归一化（2026-09-29 修）：start/end 统一为 `YYYY-MM-DD`，
        # 防腾讯备用源拿到混合格式 URL 恒返 0 行（详见 normalize_date_arg docstring）。
        # 仅归一传给源适配器的形态，不改主源（新浪）既有调用形态与其余适配器。
        start_date = normalize_date_arg(start_date)
        end_date = normalize_date_arg(end_date)
        # 🔴 入口全形入参归一（2026-09-29 修）：`689009.SH` → `689009`，
        # 否则 `to_tx_symbol` 产出 `sh689009.SH` ⇒ 腾讯 `param error` ⇒ 全形入参恒返 0 行。
        # **对裸码的既有行为逐字节不变**（生产调用方均传裸码，故此前无症状）。
        symbol = normalize_symbol(symbol)
        rng = f"{start_date}~{end_date}"

        # 🔴🔴 2026-10-09 DSH 修 · **本日实测事故的根治**（原先 `pre_close`/`pct_chg` 整列为 None）：
        #   两个源分支里 `prev_close` 都**只在本次请求窗口内滚动**（见 `_get_kline_daily_sina`
        #   / `_get_kline_daily_tx` 的 `prev_close = None` 起手）⇒ **窗口第一行永远没有前收**。
        #   平时无害（窗口跨多日，第二行起自然续上）；但当天主源（新浪）大面积返空、备用源
        #   （腾讯）**只回 1 行**时 ⇒ 唯一那行就是第一行 ⇒ `pre_close`/`pct_chg` **全为 None**
        #   （2026-10-08 实测 **5,557/5,557 行 pct_chg 为 NULL**）⇒ 依赖涨跌幅的链路（涨停梯队、
        #   放量强势、动能组 `_add_momentum`、情绪/进化）**静默失效**且不报错。
        #   修法：**取数窗口向前多要 12 个自然日**（必含上一交易日），让源自己带回前收；
        #   取回后**按调用方原窗口裁剪**，对外返回范围与语义**完全不变**。
        _fetch_start = (dt.date.fromisoformat(start_date) - dt.timedelta(days=12)).strftime("%Y-%m-%d")

        def _trim_to_window(rs: list[dict]) -> list[dict]:
            """裁剪回调用方窗口；**首行仍缺前收则打 WARNING**（不留静默失效）。"""
            kept = [r for r in rs if start_date <= str(r.get("trade_date")) <= end_date]
            if kept and kept[0].get("pre_close") in (None, 0):
                logger.warning(
                    "[K线源] 窗口首行仍无 pre_close（无法续前收）: %s | %s | 首行=%s —— "
                    "该行的 pct_chg 会是 None，依赖涨跌幅的链路当心",
                    symbol, rng, kept[0].get("trade_date"),
                )
            return kept

        # 主源：新浪
        reason: str | None = None
        try:
            recs = self._get_kline_daily_sina(symbol, _fetch_start, end_date, adjust)
            if recs:
                if expect_today:
                    recs = self._fill_stale_tail_from_tx(symbol, _fetch_start, end_date, adjust, recs)
                return _trim_to_window(recs)
            reason = "返空"  # 守卫已在该源分支内记过一行 WARNING（该源返空 ⇒ 已切源）
        except Exception as exc:  # noqa: BLE001
            reason = f"{type(exc).__name__}: {str(exc)[:80]}"
            # 2026-10-08：降为 INFO —— 这是**正常兜底**，不是故障（见模块 docstring 的降噪口径）。
            logger.info("[K线源] 主源(新浪)失败 ⇒ 切换备用源(腾讯): %s | %s | 原因=%s", symbol, rng, reason)
        # 备用源：腾讯（同样用前推窗口，保证能带回上一交易日的前收）
        recs = self._get_kline_daily_tx(symbol, _fetch_start, end_date, adjust)
        if recs:
            # 🔴 冗余失败可见化（2026-09-29）；🔻 级别降噪（2026-10-08）：
            # 主源失败/返空而备用源承接 = **正常兜底**，不是故障 ⇒ 打 **INFO**（**文案一字不改**，
            # 仍可 grep、仍可统计「当日单源运行次数」）。理由：当日实测该情况 7,171 次/8,012 行
            # WARNING ⇒ 会把**真错**（如「全部源返空」的停牌票）淹掉。
            # 判据：**只有**「全部源返空 ⇒ 源缺」保留 WARNING。稳定前缀：`[K线源]`（见模块 docstring）。
            logger.info(
                "[K线源] 主源(新浪)失败 ⇒ 备用源(腾讯)承接: %s | %s | 原因=%s | 备用源=%d条",
                symbol, rng, reason, len(recs),
            )
            return _trim_to_window(recs)
        logger.warning("[K线源] 全部源返空 ⇒ 源缺: %s | %s | 主源原因=%s", symbol, rng, reason)
        return []

    def _fill_stale_tail_from_tx(
        self, symbol: str, start_date: str, end_date: str, adjust: str, recs: list[dict]
    ) -> list[dict]:
        """主源非空但最新交易日 < 期望截止日 → 用腾讯补缺失尾日行（盘后当日数据应到未到）。

        只补主源最新交易日之后的尾行；pre_close/change/pct_chg 从主源末行 close 续链。
        腾讯无更晚行（当日未出/停牌）则原样返回，不改变主源结果。
        """
        last = recs[-1]["trade_date"].replace("-", "")
        if last >= end_date.replace("-", ""):
            return recs
        tx = self._get_kline_daily_tx(symbol, start_date, end_date, adjust)
        tail = [r for r in tx if r["trade_date"].replace("-", "") > last]
        if not tail:
            return recs
        prev = recs[-1]["close"]
        for r in tail:
            r["pre_close"] = prev
            r["change"] = round(r["close"] - prev, 4)
            r["pct_chg"] = round((r["close"] / prev - 1) * 100, 4) if prev else None
            prev = r["close"]
        logger.info(
            "主源滞后，腾讯补尾日 %s: +%d 条（%s~%s）",
            symbol, len(tail), tail[0]["trade_date"], tail[-1]["trade_date"],
        )
        return recs + tail

    # ---------- 指数日线 ----------

    @retry(max_tries=3)
    def get_index_daily(self, sina_symbol: str, start_date: str, end_date: str | None = None) -> list[dict]:
        """指数日线（新浪）。sina_symbol 如 sh000300。"""
        self._throttle()
        if end_date is None:
            end_date = dt.date.today().strftime("%Y%m%d")
        df = ak.stock_zh_index_daily(symbol=sina_symbol)
        if df is None or df.empty:
            return []
        records = []
        prev_close = None
        for _, row in df.iterrows():
            d = str(row["date"])[:10]
            if not (start_date.replace("-", "") <= d.replace("-", "") <= end_date.replace("-", "")):
                prev_close = float(row["close"])
                continue
            close = float(row["close"])
            records.append(
                {
                    "trade_date": d,
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": close,
                    "vol": float(row["volume"]) / 100.0,
                    "amount": None,
                    "pre_close": prev_close,
                    "change": round(close - prev_close, 4) if prev_close else None,
                    "pct_chg": round((close / prev_close - 1) * 100, 4) if prev_close else None,
                }
            )
            prev_close = close
        return records

    # ---------- 分钟线 ----------

    @staticmethod
    def _probe_sina_minute_blocked() -> str:
        """轻量探测新浪分钟线端点，给出**准确**的失败原因（只在该源已失败时调用，成本可忽略）。"""
        import requests

        url = (
            "https://quotes.sina.cn/cn/api/jsonp_v2.php/var%20_=/"
            "CN_MarketDataService.getKLineData?symbol=sh600519&scale=5&ma=no&datalen=1"
        )
        try:
            r = requests.get(
                url,
                timeout=8,
                headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"},
            )
            if r.status_code == 456 or "拒绝访问" in r.text:
                return "HTTP %s 拒绝访问 ⇒ **源侧 IP 反爬**，非格式问题" % r.status_code
            if r.status_code == 200 and "=(" in r.text:
                return "HTTP 200 且含 JSONP ⇒ 可能是真·格式变更，需查 akshare 版本"
            return "HTTP %s ⇒ 非反爬，需人工判读" % r.status_code
        except Exception as exc:  # noqa: BLE001
            return "探测失败 %s: %s" % (type(exc).__name__, exc)

    @retry(max_tries=3)
    def get_kline_minute(
        self,
        symbol: str,
        freq: str = "5",
        adjust: str = "qfq",
    ) -> list[dict]:
        """单只股票分钟线（新浪源，仅返回最近约 8 个交易日滚动窗口）。

        freq: 1 / 5 / 15 / 30 / 60（分钟）

        🔴 2026-09-14 诊断更正（DSH 亲测，3 轮采样，脚本 `dsh_diag_net_flap.py`）：
        本方法失败**不是**"返回体格式变更"，而是 **源侧对本机 IP 反爬/限流**：
          · 新浪分钟线端点稳定返回 **HTTP 456 + 「拒绝访问」HTML**
            （原文含「你的 IP 存在异常访问(例如: 爬虫/攻击/探测 等)」）⇒ akshare 拿到 HTML，
            `data_text.split("=(")[1]` 越界 ⇒ 裸 IndexError。
          · 东财 `push2his` 分钟线**间歇**（3 次采样 = 200 / 连接重置 / 连接重置）；
            腾讯分钟线域名 `web.ifzq.gtimg.cn` **不可达**。
          · 对照：baidu 200×3、腾讯实时 `qt.gtimg.cn` 200×3 ⇒ **本机网络正常**，是**源侧限流**。
        ⇒ **2026-09-11 我把同一现象误判为"返回体变更"，此处更正。**
        ⚠️ **未采取的方案**：用本机 Clash 代理换出口 IP 绕反爬 —— 灰色做法且会恶化 IP 信誉，
        **需老大拍板**，不在代码里擅自启用。
        """
        self._throttle()
        try:
            df = ak.stock_zh_a_minute(
                symbol=to_sina_symbol(symbol),
                period=freq,
                adjust=adjust,
            )
        except (IndexError, KeyError, ValueError) as exc:
            # 属"源/格式失败"不是"网络失败" → 抛 SourceFormatError：不重试、不计熔断。
            # 2026-09-11 事故根因：此处抛裸 IndexError → @retry 记 3 次失败 → 两只股票即触发
            # 全局熔断 → 首页「数据源失败 / 数据源熔断中」（连腾讯快照源一起被误伤）。
            # 2026-09-14：附上**源侧探测结论**，让"是反爬还是真格式变更"一眼可判（我在 09-11 判错过）。
            raise SourceFormatError(
                f"ak.stock_zh_a_minute 取数失败（{type(exc).__name__}: {exc}）"
                f"；源侧探测：{self._probe_sina_minute_blocked()}"
            ) from exc
        if df is None or df.empty:
            return []
        records = []
        for _, row in df.iterrows():
            trade_time = str(row["day"])[:19]
            records.append(
                {
                    "trade_time": trade_time,
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "vol": float(row["volume"]) / 100.0,  # 股 -> 手
                    "amount": float(row["amount"]),
                }
            )
        return records
