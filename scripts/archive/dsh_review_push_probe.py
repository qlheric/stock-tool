"""临时探针：验证今日决策四层数据文本。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.review_push_service import _hybrid_decision_text


def main():
    print("=== 今日决策文本 ===")
    print(_hybrid_decision_text())


if __name__ == "__main__":
    main()
