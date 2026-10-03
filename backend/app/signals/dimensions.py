"""信号维度模块：五个维度各自输出信号列表与分值。

每个维度函数签名：evaluate(..., ctx) -> {score: -100~100, signals: [{name, desc, points}]}
"""

from app.services.big_deal_guard import filter_big_deal_dicts


# ============================================================
# 技术面（权重 30%）
# ============================================================

def evaluate_technical(klines: list, indicators: dict, params: dict | None = None) -> dict:
    """技术面信号：基于指标表与K线。

    信号规则（参照技术方案 5.3）：
    MACD金叉 +20 / 死叉 -20；均线多头 +15 / 空头 -15；
    突破60日新高 +15 / 跌破60日新低 -15；KDJ金叉 +10 / 死叉 -10；
    站上MA20 +8 / 跌破 -8；RSI超卖 +8 / 超买 -8；
    放量上涨 +6 / 放量下跌 -12；顶背离 -18 / 底背离 +18
    """
    params = params or {}
    if len(klines) < 30:
        return {"score": 0, "signals": []}

    k = klines[-1]
    t = indicators.get(k.trade_date)
    if t is None:
        return {"score": 0, "signals": []}
    prev = indicators.get(klines[-2].trade_date) if len(klines) >= 2 else None

    close = k.close or 0
    score = 0
    signals = []

    def add(name, desc, points):
        nonlocal score
        score += points
        signals.append({"name": name, "desc": desc, "points": points})

    # MACD 金叉/死叉
    if prev and prev.macd_dif is not None and t.macd_dif is not None and t.macd_dea is not None:
        if prev.macd_dif <= prev.macd_dea and t.macd_dif > t.macd_dea:
            add("MACD金叉", "DIF上穿DEA", 20)
        elif prev.macd_dif >= prev.macd_dea and t.macd_dif < t.macd_dea:
            add("MACD死叉", "DIF下穿DEA", -20)

    # 均线排列
    if all(x is not None for x in (t.ma5, t.ma10, t.ma20, t.ma60)):
        if t.ma5 > t.ma10 > t.ma20 > t.ma60:
            add("均线多头", "MA5>MA10>MA20>MA60", 15)
        elif t.ma5 < t.ma10 < t.ma20 < t.ma60:
            add("均线空头", "MA5<MA10<MA20<MA60", -15)

    # 突破/跌破 60 日极值
    if len(klines) > 61:
        window = klines[-61:-1]
        prev_high = max(x.high or 0 for x in window)
        prev_low = min(x.low or 0 for x in window)
        if close > prev_high:
            add("突破60日新高", f"收盘{close:.2f}突破{prev_high:.2f}", 15)
        elif close < prev_low:
            add("跌破60日新低", f"收盘{close:.2f}跌破{prev_low:.2f}", -15)

    # KDJ 金叉/死叉
    if prev and prev.kdj_k is not None and t.kdj_k is not None and t.kdj_d is not None:
        if prev.kdj_k <= prev.kdj_d and t.kdj_k > t.kdj_d:
            add("KDJ金叉", "K上穿D", 10)
        elif prev.kdj_k >= prev.kdj_d and t.kdj_k < t.kdj_d:
            add("KDJ死叉", "K下穿D", -10)

    # MA20 位置
    if t.ma20:
        if close > t.ma20:
            add("站上MA20", f"收盘{close:.2f}在MA20({t.ma20:.2f})上方", 8)
        else:
            add("跌破MA20", f"收盘{close:.2f}在MA20({t.ma20:.2f})下方", -8)

    # RSI 超买超卖
    if t.rsi14 is not None:
        if t.rsi14 < 30:
            add("RSI超卖", f"RSI14={t.rsi14:.1f}", 8)
        elif t.rsi14 > 70:
            add("RSI超买", f"RSI14={t.rsi14:.1f}", -8)

    # 放量配合
    if t.vol_ratio is not None and k.pct_chg is not None:
        if t.vol_ratio >= 2 and k.pct_chg > 0:
            add("放量上涨", f"量比{t.vol_ratio:.1f}价涨{k.pct_chg:.1f}%", 6)
        elif t.vol_ratio >= 2 and k.pct_chg < -2:
            add("放量下跌", f"量比{t.vol_ratio:.1f}价跌{k.pct_chg:.1f}%", -12)

    # 顶背离/底背离（简化：近20日价格新高但RSI未新高）
    if len(klines) > 20 and t.rsi14 is not None:
        recent_close = [x.close or 0 for x in klines[-21:]]
        recent_rsi = [indicators.get(x.trade_date).rsi14 for x in klines[-21:] if indicators.get(x.trade_date)]
        recent_rsi = [r for r in recent_rsi if r is not None]
        if len(recent_rsi) >= 15 and recent_close[-1] == max(recent_close):
            if t.rsi14 < max(recent_rsi[:-1]):
                add("顶背离", "价新高但RSI未新高", -18)
        elif len(recent_rsi) >= 15 and recent_close[-1] == min(recent_close):
            if t.rsi14 > min(recent_rsi[:-1]):
                add("底背离", "价新低但RSI未新低", 18)

    return {"score": score, "signals": signals}


# ============================================================
# 资金面（权重 25%）
# ============================================================

def evaluate_fund(stock: dict, big_deals: list, margin: list, industry_flow: dict | None, params: dict | None = None) -> dict:
    """资金面信号：大单成交 + 融资融券 + 行业资金流。

    - 当日大单净买入 >0 +10 / <0 -10（量级加权）
    - 融资余额环比增加 +8 / 减少 -8（有数据时）
    - 所属行业主力净流入 >0 +7 / <0 -7
    """
    params = params or {}
    score = 0
    signals = []

    def add(name, desc, points):
        nonlocal score
        score += points
        signals.append({"name": name, "desc": desc, "points": points})

    # 大单：今日买入/卖出金额统计
    # 求和前按保守判据去重（`big_deal_guard`：仅 >=50 行逐字重复的整段，同秒真多笔保留）。
    # 注意：读取窗口 <=50 行时本调用恒为无损 no-op；真正的守卫在查询侧
    # （`signal_service` / `stock_service` / `alert_service` 的 `filter_big_deals`）。
    if big_deals:
        big_deals = filter_big_deal_dicts(big_deals)
        buy_amt = sum(d.get("amount") or 0 for d in big_deals if d.get("deal_type", "").find("买") >= 0)
        sell_amt = sum(d.get("amount") or 0 for d in big_deals if d.get("deal_type", "").find("卖") >= 0)
        net = buy_amt - sell_amt
        if abs(net) > 0:
            pts = 10 if net > 0 else -10
            add("大单资金", f"大单净{'买入' if net > 0 else '卖出'} {abs(net)/1e8:.2f}亿", pts)

    # 融资融券：最新 vs 前一日
    if len(margin) >= 2:
        latest, prev = margin[0], margin[1]
        if latest.margin_balance is not None and prev.margin_balance is not None and prev.margin_balance > 0:
            chg = (latest.margin_balance / prev.margin_balance - 1) * 100
            if chg > 0.5:
                add("融资增加", f"融资余额环比{chg:.1f}%", 8)
            elif chg < -0.5:
                add("融资减少", f"融资余额环比{chg:.1f}%", -8)

    # 行业资金流
    if industry_flow and industry_flow.get("main_net_inflow"):
        inflow = industry_flow["main_net_inflow"]
        if inflow > 0:
            add("行业资金流入", f"{stock.get('industry', '')}主力净流入{inflow/1e8:.2f}亿", 7)
        elif inflow < 0:
            add("行业资金流出", f"{stock.get('industry', '')}主力净流出{abs(inflow)/1e8:.2f}亿", -7)

    return {"score": score, "signals": signals}


# ============================================================
# 资讯情绪面（权重 15%）
# ============================================================

def evaluate_news(stock: dict, news: list, params: dict | None = None) -> dict:
    """资讯情绪面信号：基于新闻情感分析。

    每条新闻 sentiment_score (-100~100)，汇总为维度分：
    - 多空各取最强 3 条，净情感映射 ±20
    - 重大利空（<-60）额外 -10；重大利好（>60）额外 +10
    """
    params = params or {}
    if not news:
        return {
            "score": 0,
            "signals": [{"name": "资讯未接入", "desc": "暂无新闻数据", "points": 0}],
        }

    score = 0
    signals = []
    positives = sorted([n for n in news if n.get("sentiment_score", 0) > 0], key=lambda n: n["sentiment_score"], reverse=True)[:3]
    negatives = sorted([n for n in news if n.get("sentiment_score", 0) < 0], key=lambda n: n["sentiment_score"])[:3]

    for n in positives:
        pts = min(10, n["sentiment_score"] / 10)
        score += pts
        signals.append(
            {
                "name": f"利好·{n.get('sentiment_label', '利好')}",
                "desc": n.get("title", "")[:24],
                "points": round(pts, 1),
            }
        )
    for n in negatives:
        pts = max(-10, n["sentiment_score"] / 10)
        score += pts
        signals.append(
            {
                "name": f"利空·{n.get('sentiment_label', '利空')}",
                "desc": n.get("title", "")[:24],
                "points": round(pts, 1),
            }
        )

    # 重大事件加权
    strong_neg = [n for n in news if n.get("sentiment_score", 0) <= -60]
    strong_pos = [n for n in news if n.get("sentiment_score", 0) >= 60]
    if strong_neg:
        score -= 10
        signals.append({"name": "重大利空", "desc": strong_neg[0].get("title", "")[:24], "points": -10})
    if strong_pos:
        score += 10
        signals.append({"name": "重大利好", "desc": strong_pos[0].get("title", "")[:24], "points": 10})

    return {"score": round(max(-100, min(100, score)), 1), "signals": signals}


# ============================================================
# 衍生品面（权重 15%）
# ============================================================

def evaluate_futures(futures: list, params: dict | None = None) -> dict:
    """衍生品面信号：股指期货基差与持仓变化（市场级情绪）。

    - 升水（premium_rate > 0）看多 +10；贴水扩大（<-1.5%）偏空 -10
    - 持仓量环比增加 +5 / 减少 -5（资金进场/离场）
    """
    params = params or {}
    if not futures:
        return {"score": 0, "signals": [{"name": "期货数据不足", "desc": "股指期货基差数据暂缺", "points": 0}]}

    score = 0
    signals = []

    def add(name, desc, points):
        nonlocal score
        score += points
        signals.append({"name": name, "desc": desc, "points": points})

    # 取 IF（沪深300）为主参考
    if_fut = next((f for f in futures if f.fut_code == "IF0"), futures[0])
    if if_fut.premium_rate is not None:
        if if_fut.premium_rate > 0:
            add("期货升水", f"IF基差{if_fut.basis:.1f}升水{if_fut.premium_rate:.2f}%", 10)
        elif if_fut.premium_rate < -1.5:
            add("期货深贴水", f"IF基差{if_fut.basis:.1f}贴水{abs(if_fut.premium_rate):.2f}%", -10)

    return {"score": score, "signals": signals}


# ============================================================
# 基本面（权重 20%）：财务 + 估值
# ============================================================

def evaluate_fundamental(financial: list, valuation: dict, params: dict | None = None) -> dict:
    """基本面信号：财务质量 + 估值水平。

    - 净利润同比 >10% +8 / <-10% -8
    - ROE >10% +6 / <5% -3
    - PE(TTM) 为正且 <15 低估 +6；>50 高估 -6；负 PE -4
    - PB <1 +4；>5 -4
    """
    params = params or {}
    score = 0
    signals = []

    def add(name, desc, points):
        nonlocal score
        score += points
        signals.append({"name": name, "desc": desc, "points": points})

    if financial:
        latest = financial[0]
        # 净利润同比
        if latest.get("profit_yoy") is not None:
            yoy = latest["profit_yoy"]
            if yoy > 10:
                add("净利增长", f"净利润同比+{yoy:.1f}%", 8)
            elif yoy < -10:
                add("净利下滑", f"净利润同比{yoy:.1f}%", -8)
        # ROE
        if latest.get("roe") is not None:
            roe = latest["roe"]
            if roe > 10:
                add("高ROE", f"ROE {roe:.1f}%", 6)
            elif roe < 5:
                add("低ROE", f"ROE {roe:.1f}%", -3)

    # 估值
    pe = valuation.get("pe_ttm", {}).get("value") if valuation else None
    pb = valuation.get("pb", {}).get("value") if valuation else None
    if pe is not None:
        if pe > 0 and pe < 15:
            add("估值低估", f"PE(TTM) {pe:.1f}", 6)
        elif pe > 50:
            add("估值高估", f"PE(TTM) {pe:.1f}", -6)
        elif pe < 0:
            add("PE为负", f"PE(TTM) {pe:.1f}（亏损）", -4)
    if pb is not None:
        if pb < 1:
            add("破净", f"PB {pb:.2f}", 4)
        elif pb > 5:
            add("高PB", f"PB {pb:.2f}", -4)

    return {"score": score, "signals": signals}

def evaluate_market(market: dict, params: dict | None = None) -> dict:
    """外围市场面信号：美股/港股指数隔夜表现。

    取主要指数（标普/纳指/道指/恒生）最新涨跌幅均值映射：
    均涨 >0.5% +10；<-0.5% -10；否则 0
    """
    params = params or {}
    items = [m for m in market.values() if m.get("pct_chg") is not None and m.get("item_name") not in ("USD/CNY",)]
    if not items:
        return {"score": 0, "signals": [{"name": "外围数据不足", "desc": "国际市场数据暂缺", "points": 0}]}

    # 取各指数最近一天
    by_code = {}
    for m in market.values():
        code = m.get("item_code") or ""
        if code and code not in by_code:
            by_code[code] = m
    core = [m for m in by_code.values() if m.get("pct_chg") is not None]
    if not core:
        return {"score": 0, "signals": []}

    avg = sum(m["pct_chg"] for m in core) / len(core)
    if avg > 0.5:
        pts = 10
    elif avg < -0.5:
        pts = -10
    else:
        pts = 0
    names = "、".join(m.get("item_name", "") for m in core[:4])
    return {
        "score": pts,
        "signals": [
            {
                "name": "外围指数" + ("偏强" if pts > 0 else "偏弱" if pts < 0 else "平稳"),
                "desc": f"{names} 均涨跌{avg:.2f}%",
                "points": pts,
            }
        ],
    }
