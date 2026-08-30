# 统计各增强数据覆盖的股票数
import sqlite3

con = sqlite3.connect(r"G:\workagent1\stock-tool\data\stock_tool.db")
total = con.execute("SELECT COUNT(*) FROM stock_basic").fetchone()[0]

queries = {
    "新闻(stock_news)": "SELECT COUNT(DISTINCT ts_code) FROM stock_news",
    "财务(financial_metric)": "SELECT COUNT(DISTINCT ts_code) FROM financial_metric",
    "估值(valuation_daily)": "SELECT COUNT(DISTINCT ts_code) FROM valuation_daily",
    "K线(kline_daily)": "SELECT COUNT(DISTINCT ts_code) FROM kline_daily",
    "指标(indicator_daily)": "SELECT COUNT(DISTINCT ts_code) FROM indicator_daily",
}
print(f"股票总数: {total}")
for label, sql in queries.items():
    n = con.execute(sql).fetchone()[0]
    print(f"{label}: {n} 只 ({n/total*100:.1f}%)")
con.close()
