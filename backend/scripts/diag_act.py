"""临时脚本：查看市场活跃度接口完整数据。"""
import akshare as ak

df = ak.stock_market_activity_legu()
print("形状:", df.shape)
print("列:", list(df.columns))
print(df.to_string()[:1500])
