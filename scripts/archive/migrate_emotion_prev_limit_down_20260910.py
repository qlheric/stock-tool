# -*- coding: utf-8 -*-
"""task18 P0-1 迁移脚本（迁移脚本先行）：emotion_daily 加 prev_limit_down_avg_pct 列 + 回填。

create_all 不会给已有表补列，故必须迁移脚本先行 ALTER TABLE（DSH 拍板 20260910-1500 批准）。
只对显式 --db 传入的数据库执行；默认拒绝生产库文件名 stock_tool.db。

用法（backend/ 目录下，隔离测试库）：
    .venv/Scripts/python.exe scripts/migrate_emotion_prev_limit_down_20260910.py \
      --db G:/workagent1/stock-tool/data/stock_tool_test.db

步骤：①ALTER TABLE ADD COLUMN prev_limit_down_avg_pct FLOAT（幂等）；
     ②回填现有 emotion_daily 行的该列（复用 emotion_service._calc_prev_limit_down_performance
       的 limit_down 档 avg_pct，只 UPDATE 新列、不动乐咕字段，避免覆盖真实活跃度数据）。
"""
import argparse
import sqlite3
import sys
from pathlib import Path

# 直接 `python scripts/x.py` 时 sys.path 只含 scripts/，补 backend/ 使 app 可导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PRODUCTION_NAME = "stock_tool.db"  # 生产库文件名，禁止迁移（铁律：只动测试库）


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="目标 SQLite 数据库路径（测试库）")
    ap.add_argument("--skip-backfill", action="store_true", help="只 ALTER 不回填")
    args = ap.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print(f"数据库不存在: {db_path}")
        return 1
    if db_path.name == PRODUCTION_NAME:
        print(f"拒绝迁移生产库 {db_path}（铁律：只动测试库）")
        return 1

    # ①ALTER TABLE（幂等）
    con = sqlite3.connect(db_path, timeout=120)
    cur = con.cursor()
    cols = [r[1] for r in cur.execute("PRAGMA table_info(emotion_daily)").fetchall()]
    if "prev_limit_down_avg_pct" not in cols:
        cur.execute("ALTER TABLE emotion_daily ADD COLUMN prev_limit_down_avg_pct FLOAT")
        con.commit()
        print("ALTER TABLE emotion_daily ADD COLUMN prev_limit_down_avg_pct FLOAT 完成")
    else:
        print("已含 prev_limit_down_avg_pct 列，跳过 ALTER")
    cols2 = [r[1] for r in cur.execute("PRAGMA table_info(emotion_daily)").fetchall()]
    con.close()
    assert "prev_limit_down_avg_pct" in cols2, "加列失败"

    # ②回填（复用 emotion_service 纯计算，只 UPDATE 新列）
    if args.skip_backfill:
        print("--skip-backfill 指定，跳过回填")
        return 0
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker

    from app.models.emotion import EmotionDaily
    from app.services.emotion_service import _calc_prev_limit_down_performance

    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    Session = sessionmaker(bind=engine)
    db = Session()
    n = 0
    try:
        dates = db.execute(select(EmotionDaily.trade_date).order_by(EmotionDaily.trade_date)).scalars().all()
        for d in dates:
            v = _calc_prev_limit_down_performance(db, d)["limit_down"]["avg_pct"]
            db.execute(
                EmotionDaily.__table__.update()
                .where(EmotionDaily.trade_date == d)
                .values(prev_limit_down_avg_pct=v)
            )
            n += 1
        db.commit()
    finally:
        db.close()
    print(f"回填完成: {n} 行 emotion_daily.prev_limit_down_avg_pct")
    return 0


if __name__ == "__main__":
    sys.exit(main())
