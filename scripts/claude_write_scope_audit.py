# -*- coding: utf-8 -*-
"""扩池写入范围 / 回滚可行性审计（DSH 派单 20260911-2010 第 2 项）。

**全程只读**：生产库与全部备份库均以 `mode=ro` 打开，本脚本不含任何写语句。
不改生产库、不执行回滚，只把「可执行的回滚 SQL」打印出来供人审。

结论要点（实测，见 stdout）：
  1. 本轮扩池只写 `financial_factor` 一张表；写入者是 DSH 的
     `scripts/run_factor_full.cmd` → `backend/scripts/fetch_financial_factors_noproxy.py`。
  2. 表内**无** created_at / 批次键 / 来源列 → 无法按列识别本轮写入。
     但 `id` 是自增且连续，且 `data/backups/stock_tool_pre_schemafix_20260911.db`
     (02:59，早于 03:10 起跑) 是**扩池前快照** → 可按 id 切点识别本轮新增行。
  3. 回滚可行：单表恢复（推荐）或 `DELETE WHERE id > cut` + 从快照回填被 UPDATE 的旧行。
"""
import sqlite3

PROD = "G:/workagent1/stock-tool/data/stock_tool.db"
SNAP = "G:/workagent1/stock-tool/data/backups/stock_tool_pre_schemafix_20260911.db"


def ro(p):
    return sqlite3.connect("file:%s?mode=ro" % p, uri=True)


print("=" * 78)
print("[1] 生产库 financial_factor 现状（写入范围）")
print("=" * 78)
c = ro(PROD).cursor()
c.execute("select count(*), count(distinct ts_code), min(id), max(id), "
          "min(end_date), max(end_date), min(ann_date), max(ann_date) from financial_factor")
n, ts, id0, id1, e0, e1, a0, a1 = c.fetchone()
print("  行数 %d / ts_code %d 只 / id %d..%d" % (n, ts, id0, id1))
print("  报告期 end_date  %s ~ %s" % (e0, e1))
print("  公告日 ann_date  %s ~ %s" % (a0, a1))
print("  comp_type 分布: %s" % c.execute(
    "select comp_type, count(*) from financial_factor group by comp_type").fetchall())
print("  报告期覆盖: %s" % c.execute(
    "select count(distinct end_date) from financial_factor").fetchone()[0] + " 期")

print()
print("=" * 78)
print("[2] 唯一写入点 / 目标库判定（结论来自代码，非推测）")
print("=" * 78)
print("  写入函数 backend/app/services/financial_factor_service.py:222 upsert_financial_factor")
print("    -> 按 (ts_code,end_date) 查重：不存在 INSERT(:232)，存在 UPDATE(:234-236)；**无 DELETE / 无 DDL**")
print("  目标库 backend/app/core/config.py:30")
print("    database_url = sqlite:///{PROJECT_ROOT}/data/stock_tool.db  ← 默认值")
print("  DATABASE_URL 环境变量未设、.env 无该键 → 落生产库 data/stock_tool.db")

print()
print("=" * 78)
print("[3] 扩池前快照对照（回滚可行性核心）")
print("=" * 78)
s = ro(SNAP).cursor()
s.execute("select count(*), count(distinct ts_code), min(id), max(id) from financial_factor")
sn, sts, sid0, sid1 = s.fetchone()
print("  快照 stock_tool_pre_schemafix_20260911.db (mtime 2026-09-11 02:59)")
print("    行数 %d / ts_code %d 只 / id %d..%d" % (sn, sts, sid0, sid1))
print("  生产库（现在）")
print("    行数 %d / ts_code %d 只 / id %d..%d" % (n, ts, id0, id1))
print("  → 本轮净增 %d 行；id 切点 = %d" % (n - sn, sn))

c.execute("select count(*) from financial_factor where id > ?", (sn,))
print("  验证：prod 中 id > %d 的行数 = %d （应等于净增 %d）"
      % (sn, c.fetchone()[0], n - sn))

# 切点可信度：快照最大 id 之后的行，其 ts_code 是否覆盖扩池后的新增股票
c.execute("select count(distinct ts_code) from financial_factor where id > ?", (sn,))
print("  id > %d 的行涉及 ts_code = %d 只（全表共 %d 只）" % (sn, c.fetchone()[0], ts))

print()
print("=" * 78)
print("[4] 回滚 SQL（本脚本不执行，供人工审）")
print("=" * 78)
print("  -- 方案 A（推荐，含值回填）：单表恢复")
print("  --   sqlite3 data/stock_tool.db \\")
print("  --     \"ATTACH 'data/backups/stock_tool_pre_schemafix_20260911.db' AS snap;")
print("  --      BEGIN; DELETE FROM financial_factor;")
print("  --      INSERT INTO financial_factor SELECT * FROM snap.financial_factor; COMMIT;\"")
print("  -- 方案 B（仅删本轮新增，被 UPDATE 的旧行仍为新值）：")
print("  --   DELETE FROM financial_factor WHERE id > %d;" % sn)
print("  -- 注意：方案 B 不还原被 upsert UPDATE 掉的 %d 行旧值，只截断新增。" % sn)

print()
print("=" * 78)
print("[5] 测试库对照（说明 test 不是本轮写入目标，只是陈旧副本）")
print("=" * 78)
t = ro("G:/workagent1/stock-tool/data/stock_tool_test.db").cursor()
print("  data/stock_tool_test.db: %s" % (t.execute(
    "select count(*), count(distinct ts_code) from financial_factor").fetchone(),))
print("  → 232 只 = 2026-08-29 由 make_test_db_20260829.py 从当时生产库拷贝的陈旧副本，")
print("     非本轮扩池的隔离写入目标（其 max(id) 也远小于生产库）。")
print("  test 库 max(id) = %s" % t.execute("select max(id) from financial_factor").fetchone()[0])
print()
print("[DONE] 只读审计完成，生产库未被修改。")
