# -*- coding: utf-8 -*-
"""短线攻坚前置排查探针：确认数据家底（kline 范围 / financial_factor 覆盖率）。只读生产库。"""
import sqlite3, sys
sys.stdout.reconfigure(encoding='utf-8')
DB = 'G:/workagent1/stock-tool/data/stock_tool.db'
con = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
c = con.cursor()
def q(sql, p=()):
    c.execute(sql, p); return c.fetchall()

print('kline_daily 全范围:', q("select min(trade_date),max(trade_date),count(*) from kline_daily"))
print('2022 起交易日数:', q("select count(distinct trade_date) from kline_daily where trade_date>='2022-01-01'"))
print('全表交易日数:', q("select count(distinct trade_date) from kline_daily"))

print('\n-- 表名含 financ --')
for r in q("select name from sqlite_master where type='table' and name like '%financ%'"):
    print('  ', r[0])

try:
    print('\nfinancial_factor 列:')
    for r in q("pragma table_info(financial_factor)"):
        print('   ', r[1], r[2])
    print('行数:', q("select count(*) from financial_factor"))
    print('股票数:', q("select count(distinct ts_code) from financial_factor"))
    print('公告/报告期范围:', q("select min(end_date),max(end_date) from financial_factor"))
except Exception as e:
    print('ERR', e)

print('\n-- 已有因子表 --')
for r in q("select name from sqlite_master where type='table' order by name"):
    print('  ', r[0])
con.close()
