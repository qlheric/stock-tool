"""临时脚本：测试大盘指数实时与市场活跃度接口。"""
import akshare as ak

# 1. 新浪指数实时
try:
    df = ak.stock_zh_index_spot_sina()
    print("[OK] 新浪指数实时 rows=", len(df), "cols=", list(df.columns)[:12])
    print(df[df["代码"].isin(["sh000001", "sz399001", "sz399006"])].to_string()[:500])
except Exception as e:
    print("[FAIL] 新浪指数实时:", type(e).__name__, str(e)[:100])

# 2. 乐咕乐股市场活跃度（含涨跌家数/涨停跌停/活跃度）
try:
    df = ak.stock_market_activity_legu()
    print("[OK] 市场活跃度:", dict(df.iloc[0]))
except Exception as e:
    print("[FAIL] 市场活跃度:", type(e).__name__, str(e)[:100])

# 3. 东财涨跌家数（备用）
try:
    df = ak.stock_zh_a_spot_em()
    print("[OK] 东财全市场快照 rows=", len(df))
except Exception as e:
    print("[FAIL] 东财快照:", type(e).__name__, str(e)[:100])
