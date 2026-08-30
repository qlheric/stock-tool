import sys

sys.path.insert(0, r"G:\workagent1\stock-tool\backend")
from app.services.board_service import update_board_map

n = update_board_map()
print("板块映射最终:", n, "只")
