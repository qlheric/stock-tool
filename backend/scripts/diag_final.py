"""临时脚本：最终数据全景统计。"""
import sqlite3

con = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")

print("=== 基础数据 ===")
for t, name in [
    ("stock_basic", "股票列表"),
    ("kline_daily", "日K线"),
    ("kline_minute", "分钟线"),
    ("indicator_daily", "指标缓存"),
]:
    n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    d = con.execute(f"SELECT COUNT(DISTINCT ts_code) FROM {t}").fetchone()[0] if t != "stock_basic" else "-"
    print(f"  {name}({t}): {n} 行 ({d} 只)")

print("\n=== 资金/衍生品/国际 ===")
for t, name in [
    ("big_deal", "大单成交"),
    ("industry_flow", "行业资金流"),
    ("margin_detail", "融资融券"),
    ("futures_daily", "股指期货"),
    ("market_daily", "国际市场"),
]:
    n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(f"  {name}({t}): {n} 行")

print("\n=== 增强数据 ===")
for t, name in [
    ("stock_news", "新闻(含情感)"),
    ("financial_metric", "财务指标"),
    ("valuation_daily", "估值序列"),
]:
    n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    d = con.execute(f"SELECT COUNT(DISTINCT ts_code) FROM {t}").fetchone()[0]
    print(f"  {name}({t}): {n} 行 ({d} 只)")

print("\n=== 业务数据 ===")
for t, name in [
    ("watch_item", "自选股"),
    ("alert_rule", "预警规则"),
    ("alert_record", "预警记录"),
    ("sim_position", "模拟持仓"),
    ("sim_trade", "模拟流水"),
]:
    n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(f"  {name}({t}): {n} 行")

con.close()
