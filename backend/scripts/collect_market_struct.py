"""P1 市场结构数据首次回补脚本（也可定期手动执行）。"""
import sys

from app import models  # noqa: F401
from app.core.database import Base, engine
from app.services.fetch_market_struct_service import update_market_struct

Base.metadata.create_all(bind=engine)

if "--quick" in sys.argv:
    # 快速路径：仅龙虎榜 + 北向（概念日线耗时，跳过）
    from app.services.fetch_market_struct_service import update_lhb, update_north_history
    print("LHB:", update_lhb(days=10))
    print("NORTH:", update_north_history())
else:
    print(update_market_struct())
print("done")
